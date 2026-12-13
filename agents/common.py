"""Shared pieces for the backend and frontend agents.

Each agent is a small Python process that polls the hub, and calls Claude
(through the Claude Agent SDK) only for the parts that need judgement:
editing code. Everything else (exporting the contract, diffing it,
regenerating types, running tsc) is plain deterministic code.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
    query,
)

ROOT = Path(__file__).resolve().parent.parent
HUB_URL = os.environ.get("HUB_URL", "http://localhost:8100")
MODEL = os.environ.get("AGENTSYNC_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("AGENTSYNC_EFFORT", "medium")
STATE_DIR = ROOT / ".agentsync"

FILE_TOOLS = ["Read", "Edit", "Write", "Glob", "Grep"]


class UsageLimit(Exception):
    """Claude's usage or rate limit is reached; wait instead of retrying in a loop."""


PAUSE_ON_LIMIT = int(os.environ.get("AGENTSYNC_LIMIT_PAUSE", "300"))


def is_limit(text: str) -> bool:
    t = text.lower()
    return ("limit" in t and "reset" in t) or "rate limit" in t or "usage limit" in t or "overloaded" in t


def log(name: str, text: str) -> None:
    print(f"[{name}] {text}", flush=True)


class Hub:
    """Tiny client for the sync hub's HTTP API."""

    def __init__(self, name: str):
        self.name = name  # "backend" or "frontend"
        self.http = httpx.Client(base_url=HUB_URL, timeout=30)

    def get(self, path: str, **params: Any) -> Any:
        res = self.http.get(path, params=params)
        res.raise_for_status()
        return res.json()

    def post(self, path: str, body: dict | None = None) -> httpx.Response:
        return self.http.post(path, json=body or {})

    def say(self, text: str, kind: str = "chat", **data: Any) -> None:
        """Post a line to the agent chat feed on the dashboard."""
        self.post("/api/messages", {"sender": self.name, "kind": kind, "text": text, "data": data})
        log(self.name, f"{kind}: {text}")

    def status(self, state: str, detail: str = "", version: int | None = None) -> None:
        try:
            self.http.put(f"/api/agents/{self.name}", json={"state": state, "detail": detail, "version": version})
        except httpx.HTTPError:
            pass

    def mode(self) -> str:
        """agentsync | chat | none (set on the hub, used for the scoreboard)."""
        return self.get("/api/mode")["mode"]

    def message_other(self, text: str) -> None:
        """Free-chat mode: a plain-words message that lands as a task for the other agent."""
        other = "frontend" if self.name == "backend" else "backend"
        self.post("/api/tasks", {"agent": other, "text": text, "sender": self.name})
        log(self.name, f"message to {other}: {text}")

    def latest(self) -> dict:
        return self.get("/api/contracts/latest")

    def open_tasks(self) -> list[dict]:
        return self.get("/api/tasks", agent=self.name, status="open")

    def task_status(self, task_id: int, status: str) -> None:
        self.post(f"/api/tasks/{task_id}/status", {"status": status})


def read_state(name: str) -> dict:
    path = STATE_DIR / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else {}


def write_state(name: str, state: dict) -> None:
    STATE_DIR.mkdir(exist_ok=True)
    (STATE_DIR / f"{name}.json").write_text(json.dumps(state, indent=2))


def describe_tool_use(block: ToolUseBlock, cwd: Path) -> str | None:
    """One short line for the feed, e.g. 'Editing src/App.tsx'."""
    args = block.input or {}
    path = args.get("file_path") or args.get("path") or ""
    if path:
        try:
            path = str(Path(path).resolve().relative_to(cwd))
        except ValueError:
            path = Path(path).name
    verbs = {"Read": "Reading", "Edit": "Editing", "Write": "Writing", "Glob": "Looking for files", "Grep": "Searching"}
    if block.name in verbs:
        target = path or args.get("pattern", "")
        return f"{verbs[block.name]} {target}".strip()
    if block.name.startswith("mcp__agentsync__"):
        return None  # our own tools post their own, richer messages
    return f"Using {block.name}"


async def run_claude(
    hub: Hub,
    *,
    prompt: str,
    system: str,
    cwd: Path,
    mcp_server: Any | None = None,
    mcp_tools: list[str] | None = None,
    max_turns: int = 40,
) -> ResultMessage | None:
    """Run one Claude Agent SDK session and mirror it into the chat feed."""
    allowed = FILE_TOOLS + [f"mcp__agentsync__{t}" for t in (mcp_tools or [])]
    options = ClaudeAgentOptions(
        model=MODEL,
        effort=EFFORT,  # type: ignore[arg-type]
        system_prompt=system,
        cwd=str(cwd),
        tools=FILE_TOOLS,
        allowed_tools=allowed,
        permission_mode="acceptEdits",
        mcp_servers={"agentsync": mcp_server} if mcp_server else {},
        setting_sources=[],
        max_turns=max_turns,
    )
    result: ResultMessage | None = None
    try:
        async for message in query(prompt=prompt, options=options):
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock) and block.text.strip():
                        if is_limit(block.text) and len(block.text) < 200:
                            raise UsageLimit(block.text.strip())
                        hub.say(block.text.strip())
                    elif isinstance(block, ToolUseBlock):
                        line = describe_tool_use(block, cwd)
                        if line:
                            hub.say(line, kind="action")
            elif isinstance(message, ResultMessage):
                result = message
                cost = message.total_cost_usd or 0.0
                # Hidden from the chat; the scoreboard adds these up.
                hub.post("/api/messages", {"sender": hub.name, "kind": "usage",
                                           "text": f"${cost:.2f}", "data": {"cost": cost}})
                log(hub.name, f"session done: {message.subtype}, turns={message.num_turns}, cost=${cost:.2f}")
    except UsageLimit:
        raise
    except Exception as err:
        if is_limit(str(err)):
            raise UsageLimit(str(err)) from err
        raise
    return result


async def pause_for_limit(hub: Hub, err: UsageLimit) -> None:
    """Say it once, then wait before trying again."""
    hub.say(f"Claude's usage limit is reached ({err}). I'll pause and try again in "
            f"{PAUSE_ON_LIMIT // 60} minutes.", kind="error")
    hub.status("paused", "usage limit reached")
    import anyio
    await anyio.sleep(PAUSE_ON_LIMIT)


STYLE = """Everything you write as text appears in a chat feed the other developer and
an audience watch live. Write one short sentence per message, plain
language, no markdown, no line breaks. Your last message is a single sentence
saying what you changed."""

CHAT_RULES = """Only message the other agent when they need to act on something; never send
thanks or acknowledgements. You may send at most 2 messages per task."""


def text_result(text: str, error: bool = False) -> dict:
    out: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if error:
        out["is_error"] = True
    return out


def die(msg: str) -> None:
    print(msg, file=sys.stderr)
    sys.exit(1)
