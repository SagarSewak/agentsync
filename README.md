# AgentSync

Two coding agents, one per developer (frontend and backend), stay in sync
through one shared, versioned OpenAPI contract held in a small sync hub.
The demo app is a small expense tracker: a FastAPI backend and a React
(Vite, TypeScript) frontend.

```
backend/    FastAPI expense API (GET/POST /expenses)
frontend/   React + Vite + TypeScript app; types generated from the contract
hub/        sync hub (FastAPI + SQLite), oasdiff check, dashboard/ (React)
e2e/        Playwright browser tests
scripts/    demo helpers
```

## Setup (once)

Needs Python 3.12+, Node 20+ and oasdiff (`brew install oasdiff`).

```bash
./setup.sh
```

## Stages

Each stage is a git tag that runs on its own:
`git checkout stage-N && ./setup.sh && ./dev.sh`.

### stage-1: the hub catches a breaking rename (agents off)

```bash
./dev.sh                                  # app on http://localhost:5173
.venv/bin/python hub/check.py             # OK: no breaking changes
.venv/bin/python scripts/demo.py rename   # backend: amount -> amount_inr
.venv/bin/python hub/check.py             # red BREAKING report, exit code 1
                                          # reload the app: red "The app broke" panel
.venv/bin/python scripts/demo.py restore  # back to normal
```

`hub/contracts/v1.json` is the agreed contract, exported from the backend with
`hub/export_contract.py`. `hub/check.py` exports the backend's contract as it
is now and runs `oasdiff breaking` against the newest agreed version.

### stage-2: dashboard with version timeline and red/green diffs

```bash
./dev.sh                                  # dashboard on http://localhost:5174
.venv/bin/python scripts/demo.py seed     # v2 safe, v3 breaking rename, v4 safe
```

Click through v1 to v4 on the dashboard. Each version shows oasdiff's list of
changes (red breaking, amber warning, green safe) and a red and green line diff
of the contract. To make a change by hand:

```bash
.venv/bin/python scripts/demo.py rename
.venv/bin/python hub/check.py --propose "Rename amount to amount_inr"
.venv/bin/python scripts/demo.py reset    # backend restored, hub back to only v1
```

The hub (`hub/app.py`, port 8100) stores every version in `hub/hub.db`.
A proposal names the version it is based on; if the contract has moved on
since, the hub answers 409 and the proposer must re-base.
