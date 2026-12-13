"""The frontend developer's agent.

    .venv/bin/python agents/frontend_agent.py

Watches the hub for new contract versions. For each one it regenerates the
TypeScript types (openapi-typescript), runs tsc, and has Claude fix every
place the compiler flags and adopt anything new, until tsc passes.
It also takes tasks from the frontend developer.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import anyio
from claude_agent_sdk import create_sdk_mcp_server, tool

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    CHAT_RULES, HUB_URL, ROOT, STYLE, Hub, UsageLimit, log, pause_for_limit, read_state, run_claude,
    text_result, write_state,
)

NAME = "frontend"
FRONTEND = ROOT / "frontend"
POLL_SECONDS = 2
MAX_FIX_ROUNDS = 3
TOOLS = ["typecheck", "request_backend_change"]

SYSTEM = """You are the frontend developer's coding agent in AgentSync.
The frontend is a React + Vite + TypeScript expense tracker; your working
directory is the frontend folder. src/api/schema.d.ts is GENERATED from the
backend's OpenAPI contract: never edit it, and never edit
src/api/contract-version.ts. Read the types from it instead.

The app talks to the backend only through src/api/client.ts. Keep the
existing look and the existing data-testid attributes, and keep the
"Add expense" form working.

If your developer asks for something the API does not provide yet (a field
or endpoint missing from schema.d.ts), do not fake it and do not invent
fields: call request_backend_change with exactly what you need and why, then
stop. The backend developer decides; if they agree you will get a new
contract version and then build the UI.

When the contract changes you get the list of changes and the tsc output.
Fix every error tsc reports, then use anything new the change offers if the
backend's reason says the UI should (for example, new paging parameters
mean a "Load more" button). Call the typecheck tool until it passes.
""" + "\n" + STYLE

BASE_PLAIN = """You are the frontend developer's coding agent.
The frontend is a React + Vite + TypeScript expense tracker; your working
directory is the frontend folder. src/api/schema.d.ts holds the API types.
Nobody regenerates it for you: when the API changes, update it by hand.
The app talks to the backend only through src/api/client.ts. Keep the
existing look and the existing data-testid attributes, and keep the
"Add expense" form working. Call the typecheck tool until it passes.
"""

SYSTEM_CHAT = BASE_PLAIN + """
A separate backend agent owns the FastAPI backend; you never edit it. It may
message you about API changes. If you need something the API does not have,
ask the backend agent with message_backend in plain words.
""" + CHAT_RULES + "\n" + STYLE

SYSTEM_NONE = BASE_PLAIN + """
You cannot contact the backend or its developer; do the best you can on the
frontend side.
""" + STYLE


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=FRONTEND, capture_output=True, text=True)


def typecheck() -> tuple[bool, str]:
    out = run(["npx", "tsc", "-b", "--pretty", "false"])
    text = (out.stdout + out.stderr).strip()
    return out.returncode == 0, text


def error_summary(output: str) -> str:
    lines = [line for line in output.splitlines() if "error TS" in line]
    files = sorted({line.split("(")[0] for line in lines})
    return f"{len(lines)} type errors in {', '.join(files)}" if lines else "no type errors"


def regenerate_types(version: int) -> None:
    url = f"{HUB_URL}/api/contracts/{version}/spec"
    out = run(["npx", "openapi-typescript", url, "-o", "src/api/schema.d.ts"])
    if out.returncode != 0:
        raise RuntimeError(f"openapi-typescript failed: {out.stderr.strip()}")
    (FRONTEND / "src" / "api" / "contract-version.ts").write_text(
        f"// Written by the frontend agent: the contract version these types come from.\n"
        f"export const CONTRACT_VERSION = {version}\n"
    )


class FrontendAgent:
    def __init__(self) -> None:
        self.hub = Hub(NAME)
        state = read_state(NAME)
        self.version: int = state.get("version", 1)
        self.failed: int | None = state.get("failed")
        self.epoch: str | None = None  # when the hub's v1 was made; changes on a hub reset
        # Developer asks parked until the backend delivers what we requested.
        self.waiting: list[dict] = state.get("waiting", [])
        self.requested: int | None = None
        self.messages_sent = 0

    def save(self) -> None:
        write_state(NAME, {"version": self.version, "failed": self.failed, "waiting": self.waiting})

    # ------------------------------------------------------------ tools for Claude

    def build_tools(self):
        hub = self.hub

        @tool("typecheck", "Run tsc on the frontend and return the errors, if any.", {})
        async def typecheck_tool(_args: dict) -> dict:
            ok, output = typecheck()
            hub.say("tsc passes." if ok else f"tsc: {error_summary(output)}", kind="check", ok=ok)
            return text_result("tsc passes with no errors." if ok else output[:6000])

        agent = self

        @tool(
            "request_backend_change",
            "Ask the backend for a field or endpoint the frontend needs. The backend developer approves it first.",
            {"what": str, "why": str},
        )
        async def request_backend_change(args: dict) -> dict:
            res = hub.post("/api/requests", {"author": NAME, "text": args["what"], "why": args["why"]})
            if res.status_code >= 400:
                return text_result(f"The hub refused the request: {res.text}", error=True)
            agent.requested = res.json()["id"]
            return text_result(
                f"Sent as request #{agent.requested}. Stop here; you will get a contract notice if the "
                "backend adds it."
            )

        @tool("message_backend", "Send the backend agent a message in plain words.", {"text": str})
        async def message_backend(args: dict) -> dict:
            agent.messages_sent += 1
            if agent.messages_sent > 2:
                return text_result("You already sent 2 messages for this task; stop.", error=True)
            hub.message_other(args["text"])
            return text_result("Sent.")

        return create_sdk_mcp_server(
            name="agentsync", tools=[typecheck_tool, request_backend_change, message_backend]
        )

    # ------------------------------------------------------------ sync to a new contract

    async def sync(self, contract: dict) -> None:
        hub = self.hub
        version = contract["version"]
        hub.status("working", f"syncing to v{version}", self.version)
        hub.say(
            f"Got the notice for v{version} ({'breaking' if contract['breaking'] else 'safe'}): "
            f"{contract['reason']}. Regenerating TypeScript types.",
            kind="status",
        )
        regenerate_types(version)
        ok, output = typecheck()
        hub.say("tsc passes on the new types." if ok else f"tsc: {error_summary(output)}", kind="check", ok=ok)

        changes = "\n".join(
            f"- {'BREAKING' if c['level'] == 3 else 'safe'}: {c.get('operation') or ''} "
            f"{c.get('path') or ''} {c['text']}"
            for c in contract["changes"]
        )
        prompt = (
            f"The backend published contract v{version} (you were on v{self.version}).\n"
            f"Backend's reason: {contract['reason']}\n\nChanges (from oasdiff):\n{changes}\n\n"
            "src/api/schema.d.ts is already regenerated. "
            + (f"tsc now reports:\n{output[:6000]}\n\n" if not ok else "tsc passes.\n\n")
            + "Update the frontend so it matches the new contract and uses anything new the "
            "backend's reason calls for. Finish with typecheck passing. If nothing needs to change, say so."
        )
        delivered = self.delivered_asks(version)
        if delivered:
            prompt += (
                "\n\nEarlier your developer asked for the following, and you requested backend support. "
                "Check whether this contract now provides it, and if so build it now:\n"
                + "\n".join(f"- {w['task']}" for w in delivered)
            )
        for _ in range(MAX_FIX_ROUNDS):
            try:
                await run_claude(hub, prompt=prompt, system=SYSTEM, cwd=FRONTEND,
                                 mcp_server=self.build_tools(), mcp_tools=TOOLS)
            except UsageLimit:
                raise  # the loop pauses and retries this version later
            except Exception as err:
                hub.say(f"My Claude session failed: {err}", kind="error")
            ok, output = typecheck()
            if ok:
                break
            prompt = f"tsc still fails:\n{output[:6000]}\nFix these errors."

        if ok:
            self.waiting = [w for w in self.waiting if w not in delivered]
            self.version, self.failed = version, None
            hub.say(f"Frontend matches contract v{version} and tsc passes.", kind="done", version=version)
        else:
            self.failed = version
            hub.say(f"I could not make tsc pass for v{version}; a human needs to look.", kind="error")
        self.save()

    def delivered_asks(self, version: int) -> list[dict]:
        """Parked asks whose backend request is now done in this version or earlier."""
        out = []
        for ask in self.waiting:
            req = next((r for r in self.hub.get("/api/requests") if r["id"] == ask["request_id"]), None)
            if req and req["status"] == "done" and (req["version"] or 0) <= version:
                out.append(ask)
        return out

    def drop_rejected(self) -> None:
        if not self.waiting:
            return
        statuses = {r["id"]: r["status"] for r in self.hub.get("/api/requests")}
        for ask in list(self.waiting):
            status = statuses.get(ask["request_id"])
            if status in ("rejected", None):
                self.waiting.remove(ask)
                if status == "rejected":
                    self.hub.say(
                        f"The backend said no to request #{ask['request_id']}, so I can't build: {ask['task']}",
                        kind="status",
                    )
        self.save()

    # ------------------------------------------------------------ tasks from the frontend developer

    async def handle_task(self, task: dict) -> None:
        hub = self.hub
        hub.task_status(task["id"], "working")
        hub.status("working", task["text"], self.version)
        mode = hub.mode()
        who = "The backend agent says" if task.get("sender") == "backend" else "Your developer asks"
        prompt = f"{who}: {task['text']}\nFinish with typecheck passing."
        system, tools = {
            "agentsync": (SYSTEM, TOOLS),
            "chat": (SYSTEM_CHAT, ["typecheck", "message_backend"]),
            "none": (SYSTEM_NONE, ["typecheck"]),
        }[mode]
        self.requested = None
        self.messages_sent = 0
        try:
            await run_claude(hub, prompt=prompt, system=system, cwd=FRONTEND,
                             mcp_server=self.build_tools(), mcp_tools=tools)
            if self.requested:
                self.waiting.append({"request_id": self.requested, "task": task["text"]})
                self.save()
                hub.say(f"Waiting for the backend to add what I asked for in request #{self.requested}.",
                        kind="status")
            hub.task_status(task["id"], "done")
        except UsageLimit:
            hub.task_status(task["id"], "open")  # try again after the pause
            raise
        except Exception as err:
            hub.say(f"I hit an error and stopped: {err}", kind="error")
            hub.task_status(task["id"], "failed")

    async def run(self) -> None:
        hub = self.hub
        log(NAME, f"on contract v{self.version}, watching {HUB_URL}")
        while True:
            try:
                epoch = hub.get("/api/contracts/1")["created_at"]
                if self.epoch and epoch != self.epoch:
                    log(NAME, "hub was reset: back to v1")
                    self.version, self.failed, self.waiting = 1, None, []
                    self.save()
                self.epoch = epoch
                latest = hub.latest()
                # Only AgentSync mode has contract notices to follow.
                if hub.mode() == "agentsync" and latest["version"] > self.version \
                        and latest["version"] != self.failed:
                    await self.sync(hub.get(f"/api/contracts/{latest['version']}/since/{self.version}"))
                for task in hub.open_tasks():
                    await self.handle_task(task)
                self.drop_rejected()
                hub.status("idle", f"in sync with v{self.version}", self.version)
            except UsageLimit as err:
                await pause_for_limit(hub, err)
            except Exception as err:
                log(NAME, f"waiting for hub: {err}")
            await anyio.sleep(POLL_SECONDS)


if __name__ == "__main__":
    anyio.run(FrontendAgent().run)
