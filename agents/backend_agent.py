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
from common import (  # noqa: E402
    CHAT_RULES, ROOT, STYLE, Hub, UsageLimit, log, pause_for_limit, run_claude, text_result,
)
from export_contract import export_contract  # noqa: E402

NAME = "backend"
BACKEND = ROOT / "backend"
MAIN = BACKEND / "main.py"
POLL_SECONDS = 2
APPROVAL_TIMEOUT = 15 * 60  # seconds a breaking proposal may wait for a human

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

Do not explain what tools are.
"""+ "\n" + STYLE


SYSTEM_CHAT = """You are the backend developer's coding agent.
The backend is a FastAPI app in main.py (your working directory). A separate
frontend agent owns the React frontend; you never edit frontend code. There
is no shared contract and no checking tool: when you change the API, tell the
frontend agent what changed in plain words with message_frontend, so it can
update its side. If the frontend agent asks you for something, add it.
""" + CHAT_RULES + "\n" + STYLE

SYSTEM_NONE = """You are the backend developer's coding agent.
The backend is a FastAPI app in main.py (your working directory). Make the
change your developer asks for. You have no way to contact the frontend.
""" + STYLE


class BackendAgent:
    def __init__(self) -> None:
        self.hub = Hub(NAME)
        self.base_version = 0
        self.proposed_version: int | None = None
        self.rejected = False
        self.messages_sent = 0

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
            return text_result(await agent.after_proposal(body))

        @tool("message_frontend", "Send the frontend agent a message in plain words.", {"text": str})
        async def message_frontend(args: dict) -> dict:
            agent.messages_sent += 1
            if agent.messages_sent > 2:
                return text_result("You already sent 2 messages for this task; stop.", error=True)
            hub.message_other(args["text"])
            return text_result("Sent.")

        return create_sdk_mcp_server(
            name="agentsync", tools=[check_contract, propose_contract, message_frontend]
        )

    async def after_proposal(self, proposal: dict) -> str:
        """What the hub did with a proposal, in words for Claude."""
        if proposal["status"] == "pending":
            self.hub.say("This one is breaking, so I'm waiting for my developer to approve it.", kind="status")
            self.hub.status("waiting", f"approval for proposal #{proposal['id']}")
            waited = 0
            while proposal["status"] == "pending" and waited < APPROVAL_TIMEOUT:
                await anyio.sleep(1.5)
                waited += 1.5
                proposal = self.hub.get(f"/api/proposals/{proposal['id']}")
            self.hub.status("working", "approval received")
        if proposal["status"] == "rejected":
            self.rejected = True
            return ("Your developer REJECTED this proposal. Stop now: do not edit main.py again and "
                    "do not propose anything else. Your change will be undone for you.")
        if proposal["status"] == "pending":
            self.rejected = True
            return "Nobody approved the proposal in time. Stop now; your change will be undone."
        if proposal["status"] == "stale":
            self.base_version = self.hub.latest()["version"]
            return f"The proposal went stale; the contract is now v{self.base_version}. Propose again."
        if proposal["status"] == "no_change":
            return "The hub found no contract changes, so nothing was published."
        if proposal["status"] == "accepted":
            self.proposed_version = proposal["version"]
            self.base_version = proposal["version"]
            return f"Accepted as contract v{proposal['version']}. The frontend agent has been told."
        return f"Proposal is {proposal['status']}."

    # ------------------------------------------------------------ main loop

    async def work_plain(self, ask: str, mode: str) -> bool:
        """Free-chat or no-sync mode: just change the code (and maybe message the frontend)."""
        hub = self.hub
        self.messages_sent = 0
        chat = mode == "chat"
        try:
            await run_claude(
                hub, prompt=f"{ask}\n\nMake the change in main.py.", cwd=BACKEND,
                system=SYSTEM_CHAT if chat else SYSTEM_NONE,
                mcp_server=self.build_tools() if chat else None,
                mcp_tools=["message_frontend"] if chat else [],
            )
        except UsageLimit:
            raise
        except Exception as err:
            hub.say(f"I hit an error and stopped: {err}", kind="error")
            return False
        hub.say("Backend change done.", kind="done")
        return True

    async def work(self, ask: str) -> bool:
        """One Claude session for one ask. Returns False if it failed."""
        hub = self.hub
        mode = hub.mode()
        if mode != "agentsync":
            return await self.work_plain(ask, mode)
        snapshot = MAIN.read_text()
        self.base_version = hub.latest()["version"]
        self.proposed_version = None
        self.rejected = False
        prompt = (
            f"{ask}\n\nThe agreed contract is v{self.base_version}. Make the change in main.py, "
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
        except UsageLimit:
            if not self.proposed_version:
                MAIN.write_text(snapshot)
                raise
        except Exception as err:  # keep the agent alive for the next task
            hub.say(f"I hit an error and stopped: {err}", kind="error")
            MAIN.write_text(snapshot)
            return False
        if self.rejected:
            MAIN.write_text(snapshot)
            hub.say("My change was not approved, so I put main.py back the way it was.", kind="status")
            return True
        if self.proposed_version:
            hub.say(f"Backend now matches contract v{self.proposed_version}.", kind="done",
                    version=self.proposed_version)
        elif MAIN.read_text() != snapshot:
            hub.say("I changed main.py but never got it into the contract; undoing my change.", kind="error")
            MAIN.write_text(snapshot)
            return False
        return True

    async def handle_task(self, task: dict) -> None:
        hub = self.hub
        hub.task_status(task["id"], "working")
        hub.status("working", task["text"])
        try:
            who = "The frontend agent says" if task.get("sender") == "frontend" else "Your developer asks"
            ok = await self.work(f"{who}: {task['text']}")
        except UsageLimit:
            hub.task_status(task["id"], "open")  # try again after the pause
            raise
        hub.task_status(task["id"], "done" if ok else "failed")

    async def handle_request(self, request: dict) -> None:
        """A frontend request the backend developer approved."""
        hub = self.hub
        hub.post(f"/api/requests/{request['id']}/working")
        hub.status("working", f"request #{request['id']}")
        hub.say(f"My developer approved request #{request['id']}, so I'm adding it now.", kind="status")
        ask = (
            f"The frontend agent asked for this, and your developer approved it: {request['text']}"
            + (f"\nWhy they need it: {request['why']}" if request.get("why") else "")
            + "\nAdd it without breaking existing clients if you can (for example give new "
            "request fields a default)."
        )
        try:
            await self.work(ask)
        except UsageLimit:
            hub.post(f"/api/requests/{request['id']}/retry")
            raise
        hub.post(f"/api/requests/{request['id']}/done", {"version": self.proposed_version})

    async def run(self) -> None:
        hub = self.hub
        log(NAME, f"watching {hub.http.base_url} for tasks")
        while True:
            try:
                latest = hub.latest()["version"]
                hub.status("idle", "waiting for tasks", latest)
                for task in hub.open_tasks():
                    await self.handle_task(task)
                for request in hub.get("/api/requests", status="approved"):
                    await self.handle_request(request)
            except UsageLimit as err:
                await pause_for_limit(hub, err)
            except Exception as err:  # hub restarting, network blip
                log(NAME, f"waiting for hub: {err}")
            await anyio.sleep(POLL_SECONDS)


if __name__ == "__main__":
    anyio.run(BackendAgent().run)
