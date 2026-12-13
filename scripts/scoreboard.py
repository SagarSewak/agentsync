"""Run every scenario in every coordination mode and fill the dashboard's scoreboard.

    .venv/bin/python scripts/scoreboard.py                       # 3 scenarios x 3 modes, once each
    .venv/bin/python scripts/scoreboard.py --modes none,chat     # only some modes
    .venv/bin/python scripts/scoreboard.py --runs 2              # repeat each pair
    .venv/bin/python scripts/scoreboard.py --clear               # empty the scoreboard first

Needs ./dev.sh running. Each run resets the code and the hub, sets the mode,
gives the agents the scenario's task, then runs the scenario's browser test.
Results appear live on the dashboard's Scoreboard tab.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--modes", default="none,chat,agentsync")
    parser.add_argument("--scenarios", default="1,2,3")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--clear", action="store_true")
    args = parser.parse_args()

    if args.clear:
        httpx.delete("http://localhost:8100/api/results")
    summary = []
    for _ in range(args.runs):
        for mode in args.modes.split(","):
            for scenario in args.scenarios.split(","):
                print(f"\n=== {mode} / scenario {scenario} ===", flush=True)
                out = subprocess.run(
                    [sys.executable, str(ROOT / "scripts" / "run_scenario.py"), scenario, "--mode", mode]
                )
                summary.append((mode, scenario, out.returncode == 0))
    subprocess.run([sys.executable, str(ROOT / "scripts" / "demo.py"), "reset"])
    print("\nmode       scenario  app works")
    for mode, scenario, ok in summary:
        print(f"{mode:<10} {scenario:<9} {'yes' if ok else 'NO'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
