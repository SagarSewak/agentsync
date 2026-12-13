# AgentSync

Two coding agents, one per developer (frontend and backend), stay in sync
through one shared, versioned OpenAPI contract held in a small sync hub.
The demo app is a small expense tracker: a FastAPI backend and a React
(Vite, TypeScript) frontend.

```
backend/    FastAPI expense API (GET/POST /expenses)
frontend/   React + Vite + TypeScript app; types generated from the contract
hub/        sync hub (FastAPI + SQLite), oasdiff check, dashboard/ (React)
agents/     backend and frontend coding agents (Claude Agent SDK)
e2e/        Playwright browser tests, one per scenario
scripts/    demo helpers and the scenario runner
demo/       baseline copy of the code, restored by `scripts/demo.py reset`
```

## Setup (once)

Needs Python 3.12+, Node 20+ and oasdiff (`brew install oasdiff`).
The agents use the Claude Agent SDK, which signs in through Claude Code
(`claude` must be installed and logged in) or `ANTHROPIC_API_KEY`.
Set `AGENTSYNC_MODEL` (default `claude-opus-5-5`) and `AGENTSYNC_EFFORT`
(default `medium`) to change the model; one run of scenario 1 costs about
$4.50 on Opus 5.5.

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

### stage-3: agents on, chat feed, the broken screen fixes itself (scenario 1)

```bash
./dev.sh                                   # now also starts both agents
```

Put the app (http://localhost:5173) and the dashboard (http://localhost:5174)
side by side and click **Scenario 1: rename amount** in the dashboard's chat
panel (or type any task for either agent). What happens:

1. The backend agent edits `backend/main.py`, runs the oasdiff check and
   proposes the new contract. The app turns red because the backend changed.
2. The hub publishes v2 with a red "breaking" badge and notifies the frontend.
3. The frontend agent regenerates `src/api/schema.d.ts` with
   openapi-typescript, runs tsc (3 errors), fixes `App.tsx` until tsc passes,
   and the app repairs itself through Vite's hot reload.

Run it unattended and check it with the browser test:

```bash
.venv/bin/python scripts/run_scenario.py 1   # resets, runs, then Playwright
.venv/bin/python scripts/demo.py reset       # code and hub back to the baseline
```

`./dev.sh --no-agents` runs stage 1 and 2 behaviour on this tag.

### stage-4: frontend requests, approval pop-up, scenarios 2 and 3

```bash
./dev.sh
```

Breaking proposals now wait for the backend developer: a pop-up on the
dashboard shows the breaking changes with **Approve** and **Reject**. If you
reject, the backend agent puts `main.py` back and the contract stays as it
was. The frontend agent can also ask the backend for things it needs; the
request shows in the same pop-up, and once approved the backend agent adds
it.

The dashboard has one button per scenario:

| Scenario | Who starts it | What happens |
| --- | --- | --- |
| 1 rename `amount` to `amount_inr` | backend developer | breaking: pop-up, approve, frontend fixes itself |
| 2 add paging (`limit`, `offset`) | backend developer | safe: goes straight through, frontend adds "Load more" |
| 3 category column and dropdown | frontend developer | frontend agent requests `category`, backend developer approves, backend agent adds it, frontend builds the column and dropdown |

Unattended, each with its Playwright test (the runner plays the backend
developer and approves after 3 seconds):

```bash
.venv/bin/python scripts/run_scenario.py 1
.venv/bin/python scripts/run_scenario.py 2
.venv/bin/python scripts/run_scenario.py 3
.venv/bin/python scripts/run_scenario.py 1 --reject   # reject: nothing changes on either side
.venv/bin/python scripts/run_scenario.py 3 --manual   # you click Approve on the dashboard
```

If Claude's usage limit is reached, an agent says so once in the chat and
pauses for 5 minutes (`AGENTSYNC_LIMIT_PAUSE` seconds) before trying again.

### stage-5: scoreboard comparing no sync, free chat and AgentSync

```bash
./dev.sh
.venv/bin/python scripts/scoreboard.py          # 3 scenarios x 3 modes (9 agent runs)
```

Open the dashboard's **Scoreboard** tab (http://localhost:5174/#scoreboard).
Each run resets the code and the hub, switches the agents to one way of
coordinating, gives them the scenario's task and then runs the scenario's
browser test. The bar chart shows the share of runs where the app still
worked; the table below breaks it down by scenario, with time and Claude cost.

| Mode | What the agents can do |
| --- | --- |
| No sync | Each agent changes only its own side; neither hears from the other |
| Free chat | The agents message each other in plain words; no contract, no oasdiff, types kept up to date by hand |
| AgentSync | Shared versioned contract in the hub, oasdiff check, approvals, regenerated types and tsc |

The mode lives in the hub (`PUT /api/mode`) and the agents read it before
each task. One scenario in one mode:
`.venv/bin/python scripts/run_scenario.py 2 --mode chat`. Options:
`--modes none,chat`, `--scenarios 1,3`, `--runs 2`, `--clear`.
A full scoreboard costs roughly $30 of Claude usage on Opus 5.5 and can reach
a Claude subscription's 5-hour limit.

## Ports

| Service | URL |
| --- | --- |
| Expense app (frontend) | http://localhost:5173 |
| Dashboard | http://localhost:5174 |
| Backend API | http://localhost:8000/docs |
| Hub API | http://localhost:8100/docs |

## Before each live demo

```bash
.venv/bin/python scripts/demo.py reset   # code to demo/baseline, hub to v1, AgentSync mode
```

`scripts/demo.py snapshot` saves the current code as the new baseline (only
do this on purpose, after changing the demo app by hand).
