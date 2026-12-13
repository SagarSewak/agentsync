#!/usr/bin/env bash
# One-time setup: Python venv, npm packages, Playwright browser, oasdiff check.
set -euo pipefail
cd "$(dirname "$0")"

command -v oasdiff >/dev/null || { echo "Install oasdiff first:  brew install oasdiff"; exit 1; }
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
for dir in frontend e2e hub/dashboard; do
  [ -f "$dir/package.json" ] && (cd "$dir" && npm install --silent)
done
(cd e2e && npx playwright install chromium >/dev/null)
echo "Setup done. Start everything with ./dev.sh"
