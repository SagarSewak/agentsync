"""Compare the backend's current contract with the last agreed version.

    python hub/check.py            # against the newest hub/contracts/vN.json
    python hub/check.py --base hub/contracts/v1.json

Exit code 0 = safe for the frontend, 1 = breaking change found.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_contract import export_contract  # noqa: E402

import json  # noqa: E402

HUB = Path(__file__).resolve().parent
CONTRACTS = HUB / "contracts"

RED, GREEN, BOLD, RESET = "\033[31m", "\033[32m", "\033[1m", "\033[0m"


def latest_contract() -> Path:
    versions = sorted(
        CONTRACTS.glob("v*.json"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0)
    )
    if not versions:
        sys.exit("No contracts yet: export one to hub/contracts/v1.json first.")
    return versions[-1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=None)
    args = parser.parse_args()
    base = (args.base or latest_contract()).resolve()

    current = CONTRACTS / "current.json"
    current.write_text(json.dumps(export_contract(), indent=2) + "\n")

    print(f"{BOLD}Comparing{RESET} {base.relative_to(HUB.parent)} -> backend now")
    result = subprocess.run(
        ["oasdiff", "breaking", str(base.relative_to(HUB.parent)),
         str(current.relative_to(HUB.parent)), "--fail-on", "ERR"],
        capture_output=True, text=True, cwd=HUB.parent,
    )
    report = (result.stdout + result.stderr).strip()
    if result.returncode == 0:
        print(f"{GREEN}{BOLD}OK: no breaking changes.{RESET}")
        if report:
            print(report)
        return 0
    print(f"{RED}{BOLD}BREAKING: this change would break the frontend.{RESET}")
    print(f"{RED}{report}{RESET}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
