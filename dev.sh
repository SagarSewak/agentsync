#!/usr/bin/env bash
# Start every service for the demo. Ctrl+C stops them all.
set -uo pipefail
cd "$(dirname "$0")"
mkdir -p .logs
pids=()
start() { # name, dir, command...
  local name=$1 dir=$2; shift 2
  (cd "$dir" && exec "$@") > ".logs/$name.log" 2>&1 &
  pids+=($!)
  echo "started $name (log: .logs/$name.log)"
}
trap 'kill "${pids[@]}" 2>/dev/null; exit 0' INT TERM

start backend  backend  ../.venv/bin/uvicorn main:app --reload --port 8000
start frontend frontend npm run dev
start hub      hub      ../.venv/bin/uvicorn app:app --reload --port 8100
start dashboard hub/dashboard npm run dev

echo
echo "Expense app:  http://localhost:5173"
echo "Dashboard:    http://localhost:5174"
echo "Backend API:  http://localhost:8000/docs"
echo "Hub API:      http://localhost:8100/docs"
echo "Ctrl+C to stop."
wait
