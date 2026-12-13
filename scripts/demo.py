"""Hand-made changes for the demo, so a live run never depends on typing.

    python scripts/demo.py rename    # backend: amount -> amount_inr
    python scripts/demo.py restore   # backend: amount_inr -> amount
    python scripts/demo.py seed      # hub: v2..v4 to click through (backend is left as it was)
    python scripts/demo.py reset     # code back to demo/baseline, hub back to only v1
    python scripts/demo.py snapshot  # save the current code as demo/baseline
"""
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "backend" / "main.py"
PY = sys.executable
HUB_URL = "http://localhost:8100"
BASELINE = ROOT / "demo" / "baseline"
# The files the agents may change, and so the files a reset restores.
TRACKED = ["backend/main.py", "frontend/src"]


def rename(text: str) -> str:
    return re.sub(r"\bamount\b", "amount_inr", text)


def restore(text: str) -> str:
    return re.sub(r"\bamount_inr\b", "amount", text)


def add_note(text: str) -> str:
    return text.replace("    title: str\n", "    title: str\n    note: str | None = None\n", 1)


def add_get_one(text: str) -> str:
    return text.replace("from fastapi import FastAPI", "from fastapi import FastAPI, HTTPException", 1) + '''

@app.get("/expenses/{expense_id}", response_model=Expense, operation_id="getExpense")
def get_expense(expense_id: int) -> Expense:
    for expense in _expenses:
        if expense.id == expense_id:
            return expense
    raise HTTPException(404, "Expense not found")
'''


def propose(reason: str) -> None:
    subprocess.run([PY, str(ROOT / "hub" / "check.py"), "--propose", reason], check=False)


def hub_reset() -> None:
    req = urllib.request.Request(f"{HUB_URL}/api/reset", data=b"{}", method="POST")
    urllib.request.urlopen(req, timeout=10).read()


def snapshot() -> None:
    shutil.rmtree(BASELINE, ignore_errors=True)
    for rel in TRACKED:
        src, dest = ROOT / rel, BASELINE / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dest)
        else:
            shutil.copy2(src, dest)


def restore_baseline() -> None:
    for rel in TRACKED:
        src, dest = BASELINE / rel, ROOT / rel
        if src.is_dir():
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(src, dest)
        else:
            shutil.copy2(src, dest)
    state = ROOT / ".agentsync"
    shutil.rmtree(state, ignore_errors=True)
    state.mkdir()
    (state / "frontend.json").write_text(json.dumps({"version": 1, "failed": None}))


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    original = MAIN.read_text()
    if cmd == "rename":
        MAIN.write_text(rename(original))
    elif cmd == "restore":
        MAIN.write_text(restore(original))
    elif cmd == "reset":
        restore_baseline()
        hub_reset()
    elif cmd == "snapshot":
        snapshot()
    elif cmd == "seed":
        hub_reset()
        try:
            text = add_note(original)
            MAIN.write_text(text)
            propose("Add an optional note to each expense")
            text = rename(text)
            MAIN.write_text(text)
            propose("Rename amount to amount_inr so the currency is explicit")
            text = add_get_one(text)
            MAIN.write_text(text)
            propose("Add GET /expenses/{id} to fetch one expense")
        finally:
            MAIN.write_text(original)
    else:
        sys.exit(__doc__)
    print(f"{cmd}: done")


if __name__ == "__main__":
    main()
