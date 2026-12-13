"""Export the backend's current OpenAPI contract.

Runs in a fresh Python process so it always sees the code as it is on disk
right now (no stale imports).
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"


def export_contract(backend_dir: Path = BACKEND) -> dict:
    code = "import json, main; print(json.dumps(main.app.openapi()))"
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=backend_dir, capture_output=True, text=True
    )
    if out.returncode != 0:
        raise RuntimeError(f"Backend failed to import:\n{out.stderr}")
    return json.loads(out.stdout)


if __name__ == "__main__":
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    spec = export_contract()
    text = json.dumps(spec, indent=2)
    if dest:
        dest.write_text(text + "\n")
        print(f"wrote {dest}")
    else:
        print(text)
