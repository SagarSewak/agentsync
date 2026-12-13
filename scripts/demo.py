"""Hand-made changes for the demo, so a live run never depends on typing.

    python scripts/demo.py rename    # backend: amount -> amount_inr
    python scripts/demo.py restore   # backend: amount_inr -> amount
"""
import re
import sys
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "backend" / "main.py"


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    text = MAIN.read_text()
    if cmd == "rename":
        text = re.sub(r"\bamount\b", "amount_inr", text)
    elif cmd == "restore":
        text = re.sub(r"\bamount_inr\b", "amount", text)
    else:
        sys.exit(__doc__)
    MAIN.write_text(text)
    print(f"{cmd}: done ({MAIN.relative_to(MAIN.parent.parent)})")


if __name__ == "__main__":
    main()
