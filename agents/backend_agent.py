"""The backend developer's agent.

    .venv/bin/python agents/backend_agent.py

Waits for tasks from the backend developer (typed on the dashboard), changes
backend/main.py with Claude, then turns the code change into a contract
proposal for the hub. It never touches the frontend.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import anyio
from claude_agent_sdk import create_sdk_mcp_server, tool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hub"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, Hub, log, run_claude, text_result  # noqa: E402
from export_contract import export_contract  # noqa: E402

NAME = "backend"
BACKEND = ROOT / "backend"
MAIN = BACKEND / "main.py"
POLL_SECONDS = 2

SYSTEM = """You are the backend developer's coding agent in AgentSync.
The backend is a FastAPI app in main.py (your working directory). FastAPI
generates the OpenAPI contract from this code; the frontend is generated
from that contract by another agent, so you never edit frontend code.

How to work:
1. Make the change your developer asked for in main.py. Keep it small and
   keep the existing code style. Keep the in-memory sample data working.
2. Call check_contract to see how the API contract changes (it runs oasdiff
   against the agreed contract).
3. Call propose_contract with a one-line reason the frontend developer will
   understand, e.g. "Rename amount to amount_inr so the currency is explicit".
   If the hub says the proposal is stale, call propose_contract again: the
   tool re-bases on the newest version for you.

Everything you write as text appears in a chat feed the other developer and
an audience watch live. Write one short sentence per message, plain
language, no markdown, no line breaks. Your last message is a single sentence
saying what you changed. Do not explain what tools are."""


class BackendAgent:
    def __init__(self) -> None:
        self.hub = Hub(NAME)
        self.base_version = 0
        self.proposed_version: int | None = None

    # ------------------------------------------------------------ tools for Claude

    def build_tools(self):
        hub = self.hub
        agent = self

        @tool("check_contract", "Export the backend's contract and diff it against the agreed version.", {})
        async def check_contract(_args: dict) -> dict:
            try:
                spec = export_contract()
            except RuntimeError as err:
                return text_result(f"The backend does not import: {err}", error=True)
            diff = hub.post("/api/diff", {"spec": spec}).json()
            if not diff["changes"]:
                return text_result("No contract changes compared with the agreed version.")
            lines = [
                f"{'BREAKING' if c['level'] == 3 else 'warning' if c['level'] == 2 else 'safe'}: "
                f"{c.get('operation') or ''} {c.get('path') or ''} {c['text']}"
                for c in diff["changes"]
            ]
            verdict = "BREAKING for the frontend" if diff["breaking"] else "not breaking"
            hub.say(
                f"oasdiff says my change is {verdict} ({len(diff['changes'])} changes).",
                kind="check",
                breaking=diff["breaking"],
            )
            return text_result(f"Compared with v{diff['base_version']}: {verdict}.\n" + "\n".join(lines))

        @tool(
            "propose_contract",
            "Send the backend's current contract to the hub as a proposal.",
            {"reason": str},
        )
        async def propose_contract(args: dict) -> dict:
            try:
                spec = export_contract()
            except RuntimeError as err:
                return text_result(f"The backend does not import: {err}", error=True)
            res = hub.post(
                "/api/proposals",
                {"spec": spec, "base_version": agent.base_version, "reason": args["reason"], "author": NAME},
            )
            body = res.json()
            if res.status_code == 409:
                agent.base_version = hub.latest()["version"]
                return text_result(
                    f"{body.get('detail')} I have re-based you on v{agent.base_version}; "
                    "check your change still makes sense and call propose_contract again.",
                    error=True,
                )
            if res.status_code >= 400:
                return text_result(f"The hub refused the proposal: {body}", error=True)
            return text_result(agent.after_proposal(body))

        return create_sdk_mcp_server(name="agentsync", tools=[check_contract, propose_contract])

    def after_proposal(self, proposal: dict) -> str:
        """What the hub did with a proposal, in words for Claude."""
        if proposal["status"] == "no_change":
            return "The hub found no contract changes, so nothing was published."
        if proposal["status"] == "accepted":
            self.proposed_version = proposal["version"]
            self.base_version = proposal["version"]
            return f"Accepted as contract v{proposal['version']}. The frontend agent has been told."
        return f"Proposal is {proposal['status']}."

    # ------------------------------------------------------------ main loop

    async def handle_task(self, task: dict) -> None:
        hub = self.hub
        hub.task_status(task["id"], "working")
        hub.status("working", task["text"])
        self.base_version = hub.latest()["version"]
        self.proposed_version = None
        prompt = (
            f"Your developer asks: {task['text']}\n\n"
            f"The agreed contract is v{self.base_version}. Make the change in main.py, "
            "check the contract, then propose it."
        )
        try:
            await run_claude(
                hub,
                prompt=prompt,
                system=SYSTEM,
                cwd=BACKEND,
                mcp_server=self.build_tools(),
                mcp_tools=["check_contract", "propose_contract"],
            )
        except Exception as err:  # keep the agent alive for the next task
            hub.say(f"I hit an error and stopped: {err}", kind="error")
            hub.task_status(task["id"], "failed")
            return
        if self.proposed_version:
            hub.say(f"Backend now matches contract v{self.proposed_version}.", kind="done",
                    version=self.proposed_version)
        hub.task_status(task["id"], "done")

    async def run(self) -> None:
        hub = self.hub
        log(NAME, f"watching {hub.http.base_url} for tasks")
        while True:
            try:
                latest = hub.latest()["version"]
                hub.status("idle", "waiting for tasks", latest)
                for task in hub.open_tasks():
                    await self.handle_task(task)
            except Exception as err:  # hub restarting, network blip
                log(NAME, f"waiting for hub: {err}")
            await anyio.sleep(POLL_SECONDS)


if __name__ == "__main__":
    anyio.run(BackendAgent().run)
