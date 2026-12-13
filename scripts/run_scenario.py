"""Run a demo scenario end to end and check it with its Playwright test.

    .venv/bin/python scripts/run_scenario.py 1          # reset, run scenario 1, test
    .venv/bin/python scripts/run_scenario.py 1 --no-reset

Needs ./dev.sh running (app, hub and both agents).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from scenarios import SCENARIOS  # noqa: E402

HUB = httpx.Client(base_url="http://localhost:8100", timeout=30)
RESULTS = ROOT / ".logs" / "results.jsonl"


def reset() -> None:
    subprocess.run([sys.executable, str(ROOT / "scripts" / "demo.py"), "reset"], check=True)
    time.sleep(4)  # let uvicorn reload and Vite pick up the restored files


def decide(decision: str) -> None:
    """Play the backend developer: answer whatever waits (after a pause the audience can see)."""
    for p in HUB.get("/api/proposals", params={"status": "pending"}).json():
        time.sleep(3)
        HUB.post(f"/api/proposals/{p['id']}/{decision}")
        print(f"  {decision.rstrip('e')}ed proposal #{p['id']}")
    for r in HUB.get("/api/requests", params={"status": "pending"}).json():
        time.sleep(3)
        HUB.post(f"/api/requests/{r['id']}/{decision}")
        print(f"  {decision.rstrip('e')}ed request #{r['id']}")


def wait_until_settled(timeout: float, decision: str | None = "approve") -> str:
    """Wait for every agent task to finish and the frontend to catch up."""
    start = time.time()
    quiet_since = None
    while time.time() - start < timeout:
        if decision:
            decide(decision)
        tasks = HUB.get("/api/tasks").json()
        busy_tasks = [t for t in tasks if t["status"] in ("open", "working")]
        pending = [p for p in HUB.get("/api/proposals").json() if p["status"] == "pending"]
        res = HUB.get("/api/requests")
        requests = [r for r in res.json() if r["status"] in ("pending", "approved", "working")] \
            if res.status_code == 200 else []
        latest = HUB.get("/api/contracts/latest").json()["version"]
        agents = {a["name"]: a for a in HUB.get("/api/agents").json()}
        front = agents.get("frontend", {})
        synced = front.get("version") == latest and front.get("state") == "idle"
        messages = HUB.get("/api/messages").json()
        gave_up = any(m["kind"] == "error" for m in messages)
        if gave_up:
            return "agent error"
        if not busy_tasks and not pending and not requests and synced:
            quiet_since = quiet_since or time.time()
            if time.time() - quiet_since > 5:  # nothing new for 5 s: settled
                return "settled"
        else:
            quiet_since = None
        time.sleep(2)
    return "timeout"


def run_test(number: int) -> bool:
    out = subprocess.run(
        ["npx", "playwright", "test", f"tests/scenario{number}.spec.ts"],
        cwd=ROOT / "e2e", capture_output=True, text=True,
    )
    print(out.stdout[-2500:])
    return out.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", type=int, choices=sorted(SCENARIOS))
    parser.add_argument("--no-reset", action="store_true")
    parser.add_argument("--timeout", type=float, default=900)
    parser.add_argument("--mode", default="agentsync", choices=["agentsync", "chat", "none"],
                        help="how the agents coordinate: AgentSync, free chat, or no sync")
    parser.add_argument("--manual", action="store_true", help="wait for a human to approve on the dashboard")
    parser.add_argument("--reject", action="store_true",
                        help="reject everything, then check that nothing changed on either side")
    args = parser.parse_args()

    scenario = SCENARIOS[args.scenario]
    if not args.no_reset:
        print("Resetting code and hub to the baseline...")
        reset()
    HUB.put("/api/mode", json={"mode": args.mode})
    print(f"Mode: {HUB.get('/api/mode').json()['description']}")
    started = time.time()
    print(f"Scenario {args.scenario}: {scenario['title']}")
    for task in scenario["tasks"]:
        HUB.post("/api/tasks", json=task)
        print(f"  task -> {task['agent']} agent: {task['text']}")
    decision = None if args.manual else "reject" if args.reject else "approve"
    status = wait_until_settled(args.timeout, decision)
    if args.reject:
        latest = HUB.get("/api/contracts/latest").json()["version"]
        same = all(
            (ROOT / "demo" / "baseline" / rel).read_text() == (ROOT / rel).read_text()
            for rel in ["backend/main.py", "frontend/src/App.tsx", "frontend/src/api/schema.d.ts"]
        )
        print(f"After rejecting: contract v{latest}, code unchanged on both sides: {same}")
        if latest != 1 or not same:
            print("Scenario (rejected): FAIL")
            return 1
    seconds = round(time.time() - started)
    print(f"Agents finished: {status} after {seconds}s. Running the browser test...")
    passed = run_test(args.scenario)
    print(f"Scenario {args.scenario}: {'PASS' if passed else 'FAIL'}")
    cost = round(sum(m["data"].get("cost", 0) for m in HUB.get("/api/messages").json()
                     if m["kind"] == "usage"), 2)
    if not args.reject:
        HUB.post("/api/results", json={
            "mode": args.mode, "scenario": args.scenario, "passed": passed,
            "seconds": seconds, "cost": cost, "agents": status,
        })

    RESULTS.parent.mkdir(exist_ok=True)
    with RESULTS.open("a") as f:
        f.write(json.dumps({
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "scenario": args.scenario, "mode": args.mode, "passed": passed,
            "agents": status, "seconds": seconds, "cost": cost,
        }) + "\n")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
