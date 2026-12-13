"""Compare the backend's current contract with the last agreed version.

    python hub/check.py                         # check only
    python hub/check.py --propose "why"         # check, then send to the hub
    python hub/check.py --base hub/contracts/v1.json

The agreed version comes from the running hub (http://localhost:8100), or from
the newest hub/contracts/vN.json when the hub is not running.
Exit code 0 = safe for the frontend, 1 = breaking change found.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_contract import export_contract  # noqa: E402

HUB = Path(__file__).resolve().parent
ROOT = HUB.parent
CONTRACTS = HUB / "contracts"
HUB_URL = os.environ.get("HUB_URL", "http://localhost:8100")

RED, GREEN, YELLOW, BOLD, RESET = "\033[31m", "\033[32m", "\033[33m", "\033[1m", "\033[0m"


def hub_request(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        HUB_URL + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return res.status, json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"{}")


def hub_latest() -> tuple[int, dict] | None:
    try:
        _, contract = hub_request("GET", "/api/contracts/latest")
        return contract["version"], contract["spec"]
    except (urllib.error.URLError, OSError, KeyError):
        return None


def newest_file() -> Path:
    versions = sorted(CONTRACTS.glob("v*.json"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0))
    if not versions:
        sys.exit("No contracts yet: export one to hub/contracts/v1.json first.")
    return versions[-1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", type=Path, help="compare with this file instead of the hub")
    parser.add_argument("--propose", metavar="REASON", help="send the contract to the hub as a proposal")
    parser.add_argument("--author", default="backend")
    args = parser.parse_args()

    current = CONTRACTS / "current.json"
    spec = export_contract()
    current.write_text(json.dumps(spec, indent=2) + "\n")

    base_version = None
    if args.base:
        base, label = args.base.resolve(), str(args.base)
    elif (latest := hub_latest()) is not None:
        base_version, base_spec = latest
        base = CONTRACTS / "hub-latest.json"
        base.write_text(json.dumps(base_spec, indent=2) + "\n")
        label = f"hub v{base_version}"
    else:
        base = newest_file()
        label = str(base.relative_to(ROOT))

    print(f"{BOLD}Comparing{RESET} {label} -> backend now")
    result = subprocess.run(
        ["oasdiff", "breaking", str(base.relative_to(ROOT)), str(current.relative_to(ROOT)), "--fail-on", "ERR"],
        capture_output=True, text=True, cwd=ROOT,
    )
    report = (result.stdout + result.stderr).strip()
    breaking = result.returncode != 0
    if breaking:
        print(f"{RED}{BOLD}BREAKING: this change would break the frontend.{RESET}")
        print(f"{RED}{report}{RESET}")
    else:
        print(f"{GREEN}{BOLD}OK: no breaking changes.{RESET}")
        if report:
            print(report)

    if args.propose:
        if base_version is None:
            sys.exit("--propose needs the hub running (./dev.sh).")
        status, body = hub_request(
            "POST", "/api/proposals",
            {"spec": spec, "base_version": base_version, "reason": args.propose, "author": args.author},
        )
        if status >= 400:
            print(f"{RED}Hub said no ({status}): {body.get('detail')}{RESET}")
            return 1
        version = f" -> contract v{body['version']}" if body.get("version") else ""
        print(f"{YELLOW}Proposal #{body['id']}: {body['status']}{version}{RESET}")
    return 1 if breaking else 0


if __name__ == "__main__":
    sys.exit(main())
