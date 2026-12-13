"""Hand-made changes for the demo, so a live run never depends on typing.

    python scripts/demo.py rename    # backend: amount -> amount_inr
    python scripts/demo.py restore   # backend: amount_inr -> amount
    python scripts/demo.py seed      # hub: v2..v4 to click through (backend is left as it was)
    python scripts/demo.py reset     # backend restored and hub back to only v1
"""
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "backend" / "main.py"
PY = sys.executable
HUB_URL = "http://localhost:8100"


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


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    original = MAIN.read_text()
    if cmd == "rename":
        MAIN.write_text(rename(original))
    elif cmd == "restore":
        MAIN.write_text(restore(original))
    elif cmd == "reset":
        MAIN.write_text(restore(original))
        hub_reset()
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
