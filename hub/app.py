"""AgentSync hub: keeps the agreed, versioned API contract.

    cd hub && ../.venv/bin/uvicorn app:app --port 8100 --reload

The backend side sends proposals (a new contract plus the version it was
based on). The hub diffs each proposal against the current contract with
oasdiff, rejects stale ones, and saves accepted ones as the next version.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

HUB = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("HUB_DB", HUB / "hub.db"))
SEED_CONTRACT = HUB / "contracts" / "v1.json"
# Breaking proposals wait for the backend developer's yes (HUB_REQUIRE_APPROVAL=0 turns it off).
REQUIRE_APPROVAL = os.environ.get("HUB_REQUIRE_APPROVAL", "1") != "0"

BREAKING, WARNING, INFO = 3, 2, 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS contracts (
    version     INTEGER PRIMARY KEY,
    spec        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    author      TEXT NOT NULL,
    reason      TEXT NOT NULL,
    breaking    INTEGER NOT NULL DEFAULT 0,
    changes     TEXT NOT NULL DEFAULT '[]',
    proposal_id INTEGER
);
CREATE TABLE IF NOT EXISTS proposals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    base_version  INTEGER NOT NULL,
    spec          TEXT NOT NULL,
    author        TEXT NOT NULL,
    reason        TEXT NOT NULL,
    status        TEXT NOT NULL,
    breaking      INTEGER NOT NULL DEFAULT 0,
    changes       TEXT NOT NULL DEFAULT '[]',
    created_at    TEXT NOT NULL,
    decided_at    TEXT,
    version       INTEGER
);
CREATE TABLE IF NOT EXISTS messages (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    sender  TEXT NOT NULL,
    kind    TEXT NOT NULL,
    text    TEXT NOT NULL,
    data    TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    agent       TEXT NOT NULL,
    text        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    author      TEXT NOT NULL,
    text        TEXT NOT NULL,
    why         TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'pending',
    created_at  TEXT NOT NULL,
    decided_at  TEXT,
    version     INTEGER
);
CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS results (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        TEXT NOT NULL,
    mode      TEXT NOT NULL,
    scenario  INTEGER NOT NULL,
    passed    INTEGER NOT NULL,
    seconds   INTEGER NOT NULL DEFAULT 0,
    cost      REAL NOT NULL DEFAULT 0,
    agents    TEXT NOT NULL DEFAULT '',
    note      TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS agents (
    name        TEXT PRIMARY KEY,
    state       TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT '',
    version     INTEGER,
    updated_at  TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with db() as conn:
        conn.executescript(SCHEMA)
        try:  # hub.db files from stage 3/4 lack this column
            conn.execute("ALTER TABLE tasks ADD COLUMN sender TEXT")
        except sqlite3.OperationalError:
            pass
        if conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0] == 0:
            conn.execute(
                "INSERT INTO contracts (version, spec, created_at, author, reason)"
                " VALUES (1, ?, ?, 'seed', 'Initial contract exported from the backend')",
                (SEED_CONTRACT.read_text(), now()),
            )


def oasdiff_changes(base: dict, revision: dict) -> list[dict]:
    """Every change between two contracts, each with a level (3 = breaking)."""
    with tempfile.TemporaryDirectory() as tmp:
        base_file, rev_file = Path(tmp) / "base.json", Path(tmp) / "revision.json"
        base_file.write_text(json.dumps(base))
        rev_file.write_text(json.dumps(revision))
        out = subprocess.run(
            ["oasdiff", "changelog", str(base_file), str(rev_file), "-f", "json"],
            capture_output=True, text=True,
        )
    if out.returncode != 0:
        raise HTTPException(422, f"oasdiff could not read the contract: {out.stderr.strip()}")
    raw = json.loads(out.stdout or "[]") or []
    return [
        {
            "id": c.get("id"),
            "text": c.get("text"),
            "level": c.get("level", INFO),
            "operation": c.get("operation"),
            "path": c.get("path"),
        }
        for c in raw
    ]


def post_message(conn: sqlite3.Connection, sender: str, kind: str, text: str, data: dict | None = None) -> int:
    """Add a line to the feed the dashboard shows as the agents' chat."""
    cur = conn.execute(
        "INSERT INTO messages (ts, sender, kind, text, data) VALUES (?, ?, ?, ?, ?)",
        (now(), sender, kind, text, json.dumps(data or {})),
    )
    return cur.lastrowid


def describe(changes: list[dict]) -> str:
    breaking = sum(1 for c in changes if c["level"] == BREAKING)
    return f"{breaking} breaking of {len(changes)} changes" if breaking else f"{len(changes)} safe changes"


def latest_row(conn: sqlite3.Connection) -> sqlite3.Row:
    return conn.execute("SELECT * FROM contracts ORDER BY version DESC LIMIT 1").fetchone()


def contract_summary(row: sqlite3.Row) -> dict:
    changes = json.loads(row["changes"])
    return {
        "version": row["version"],
        "created_at": row["created_at"],
        "author": row["author"],
        "reason": row["reason"],
        "breaking": bool(row["breaking"]),
        "change_count": len(changes),
    }


def contract_full(row: sqlite3.Row) -> dict:
    return {**contract_summary(row), "changes": json.loads(row["changes"]), "spec": json.loads(row["spec"])}


def proposal_out(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "base_version": row["base_version"],
        "author": row["author"],
        "reason": row["reason"],
        "status": row["status"],
        "breaking": bool(row["breaking"]),
        "changes": json.loads(row["changes"]),
        "created_at": row["created_at"],
        "decided_at": row["decided_at"],
        "version": row["version"],
    }


app = FastAPI(title="AgentSync hub")
init_db()


# ---------------------------------------------------------------- contracts

@app.get("/api/contracts")
def list_contracts() -> list[dict]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM contracts ORDER BY version DESC").fetchall()
    return [contract_summary(r) for r in rows]


def _get_contract(version: str) -> sqlite3.Row:
    with db() as conn:
        if version == "latest":
            row = latest_row(conn)
        else:
            row = conn.execute("SELECT * FROM contracts WHERE version = ?", (int(version),)).fetchone()
    if row is None:
        raise HTTPException(404, f"No contract version {version}")
    return row


@app.get("/api/contracts/{version}")
def get_contract(version: str) -> dict:
    return contract_full(_get_contract(version))


@app.get("/api/contracts/{version}/since/{old}")
def changes_since(version: str, old: int) -> dict:
    """The contract plus every change between an older version and this one."""
    new_row = _get_contract(version)
    old_row = _get_contract(str(old))
    full = contract_full(new_row)
    if old_row["version"] != new_row["version"] - 1:
        full["changes"] = oasdiff_changes(json.loads(old_row["spec"]), full["spec"])
        full["breaking"] = any(c["level"] == BREAKING for c in full["changes"])
        with db() as conn:
            reasons = conn.execute(
                "SELECT version, reason FROM contracts WHERE version > ? AND version <= ? ORDER BY version",
                (old_row["version"], new_row["version"]),
            ).fetchall()
        full["reason"] = "; ".join(f"v{r['version']}: {r['reason']}" for r in reasons)
    return full


@app.get("/api/contracts/{version}/spec")
def get_contract_spec(version: str) -> dict:
    """The raw OpenAPI document, for openapi-typescript."""
    return json.loads(_get_contract(version)["spec"])


# ---------------------------------------------------------------- proposals

class ProposalIn(BaseModel):
    spec: dict[str, Any]
    base_version: int
    author: str = "backend"
    reason: str


def accept(conn: sqlite3.Connection, proposal_id: int) -> int:
    p = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
    version = latest_row(conn)["version"] + 1
    conn.execute(
        "INSERT INTO contracts (version, spec, created_at, author, reason, breaking, changes, proposal_id)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (version, p["spec"], now(), p["author"], p["reason"], p["breaking"], p["changes"], p["id"]),
    )
    conn.execute(
        "UPDATE proposals SET status = 'accepted', decided_at = ?, version = ? WHERE id = ?",
        (now(), version, proposal_id),
    )
    # A request the backend was working on is delivered by this version.
    conn.execute(
        "UPDATE requests SET status = 'done', version = ?, decided_at = ? WHERE status = 'working'",
        (version, now()),
    )
    changes = json.loads(p["changes"])
    post_message(
        conn, "hub", "notice",
        f"Contract v{version} published ({'BREAKING' if p['breaking'] else 'safe'}: {describe(changes)}). "
        f"Frontend, please sync to v{version}.",
        {"version": version, "breaking": bool(p["breaking"]), "proposal_id": p["id"]},
    )
    return version


@app.post("/api/proposals")
def create_proposal(body: ProposalIn) -> dict:
    with db() as conn:
        current = latest_row(conn)
        waiting = conn.execute("SELECT id FROM proposals WHERE status = 'pending'").fetchone()
        if waiting:
            raise HTTPException(
                409, f"Proposal #{waiting['id']} is still waiting for approval; only one change can be open at a time."
            )
        if body.base_version != current["version"]:
            with db() as log:
                post_message(
                    log, "hub", "stale",
                    f"Turned away a proposal from {body.author}: it was based on v{body.base_version}, "
                    f"but the contract is already v{current['version']}.",
                )
            raise HTTPException(
                409,
                f"Stale proposal: based on v{body.base_version}, but the contract is now "
                f"v{current['version']}. Re-base on v{current['version']} and propose again.",
            )
        changes = oasdiff_changes(json.loads(current["spec"]), body.spec)
        breaking = any(c["level"] == BREAKING for c in changes)
        status = "no_change" if not changes else "pending"
        cur = conn.execute(
            "INSERT INTO proposals (base_version, spec, author, reason, status, breaking, changes, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (body.base_version, json.dumps(body.spec), body.author, body.reason, status,
             int(breaking), json.dumps(changes), now()),
        )
        proposal_id = cur.lastrowid
        if changes:
            post_message(
                conn, body.author, "proposal",
                f"Proposal #{proposal_id} on v{body.base_version}: {body.reason}",
                {"proposal_id": proposal_id, "breaking": breaking},
            )
            if breaking and REQUIRE_APPROVAL:
                post_message(
                    conn, "hub", "approval",
                    f"Proposal #{proposal_id} would break the frontend ({describe(changes)}). "
                    "Waiting for the backend developer to approve or reject it.",
                    {"proposal_id": proposal_id, "breaking": True},
                )
            else:
                accept(conn, proposal_id)
        row = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
    return proposal_out(row)


class DiffIn(BaseModel):
    spec: dict[str, Any]


@app.post("/api/diff")
def diff_against_latest(body: DiffIn) -> dict:
    """Dry run: what would change if this contract were proposed now."""
    with db() as conn:
        current = latest_row(conn)
    changes = oasdiff_changes(json.loads(current["spec"]), body.spec)
    return {
        "base_version": current["version"],
        "breaking": any(c["level"] == BREAKING for c in changes),
        "changes": changes,
    }


@app.get("/api/proposals")
def list_proposals(status: str | None = None) -> list[dict]:
    with db() as conn:
        if status:
            rows = conn.execute("SELECT * FROM proposals WHERE status = ? ORDER BY id DESC", (status,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM proposals ORDER BY id DESC").fetchall()
    return [proposal_out(r) for r in rows]


@app.get("/api/proposals/{proposal_id}")
def get_proposal(proposal_id: int) -> dict:
    with db() as conn:
        row = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "No such proposal")
    return proposal_out(row)


def _pending_proposal(conn: sqlite3.Connection, proposal_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "No such proposal")
    if row["status"] != "pending":
        raise HTTPException(409, f"Proposal #{proposal_id} is already {row['status']}")
    return row


@app.post("/api/proposals/{proposal_id}/approve")
def approve_proposal(proposal_id: int) -> dict:
    with db() as conn:
        row = _pending_proposal(conn, proposal_id)
        if row["base_version"] != latest_row(conn)["version"]:
            conn.execute("UPDATE proposals SET status = 'stale', decided_at = ? WHERE id = ?", (now(), proposal_id))
            post_message(conn, "hub", "stale", f"Proposal #{proposal_id} went stale while it waited.")
        else:
            post_message(conn, "human:backend", "approved", f"Approved proposal #{proposal_id}.",
                         {"proposal_id": proposal_id})
            accept(conn, proposal_id)
        row = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
    return proposal_out(row)


@app.post("/api/proposals/{proposal_id}/reject")
def reject_proposal(proposal_id: int) -> dict:
    with db() as conn:
        _pending_proposal(conn, proposal_id)
        conn.execute("UPDATE proposals SET status = 'rejected', decided_at = ? WHERE id = ?", (now(), proposal_id))
        post_message(conn, "human:backend", "rejected", f"Rejected proposal #{proposal_id}.",
                     {"proposal_id": proposal_id})
        post_message(conn, "hub", "rejected",
                     f"Proposal #{proposal_id} was rejected. The contract stays as it is.",
                     {"proposal_id": proposal_id})
        row = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
    return proposal_out(row)


# ---------------------------------------------------------------- requests (frontend asks backend)

class RequestIn(BaseModel):
    author: str = "frontend"
    text: str
    why: str = ""


class RequestDone(BaseModel):
    version: int | None = None


def request_out(row: sqlite3.Row) -> dict:
    return dict(row)


@app.post("/api/requests")
def create_request(body: RequestIn) -> dict:
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO requests (author, text, why, created_at) VALUES (?, ?, ?, ?)",
            (body.author, body.text, body.why, now()),
        )
        request_id = cur.lastrowid
        post_message(conn, body.author, "request", f"Request #{request_id} for the backend: {body.text}",
                     {"request_id": request_id, "why": body.why})
        post_message(conn, "hub", "approval",
                     f"Request #{request_id} is waiting for the backend developer to approve or reject it.",
                     {"request_id": request_id})
        row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
    return request_out(row)


@app.get("/api/requests")
def list_requests(status: str | None = None) -> list[dict]:
    with db() as conn:
        if status:
            rows = conn.execute("SELECT * FROM requests WHERE status = ? ORDER BY id", (status,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM requests ORDER BY id").fetchall()
    return [request_out(r) for r in rows]


def _set_request(request_id: int, status: str, expect: str, version: int | None = None) -> dict:
    with db() as conn:
        row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "No such request")
        if row["status"] != expect:
            raise HTTPException(409, f"Request #{request_id} is {row['status']}, not {expect}")
        conn.execute(
            "UPDATE requests SET status = ?, decided_at = ?, version = COALESCE(?, version) WHERE id = ?",
            (status, now(), version, request_id),
        )
        if status in ("approved", "rejected"):
            post_message(conn, "human:backend", status, f"{status.capitalize()} request #{request_id}.",
                         {"request_id": request_id})
        if status == "rejected":
            post_message(conn, "hub", "rejected", f"Request #{request_id} was rejected; the backend will not change.",
                         {"request_id": request_id})
        row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
    return request_out(row)


@app.post("/api/requests/{request_id}/approve")
def approve_request(request_id: int) -> dict:
    return _set_request(request_id, "approved", "pending")


@app.post("/api/requests/{request_id}/reject")
def reject_request(request_id: int) -> dict:
    return _set_request(request_id, "rejected", "pending")


@app.post("/api/requests/{request_id}/working")
def start_request(request_id: int) -> dict:
    return _set_request(request_id, "working", "approved")


@app.post("/api/requests/{request_id}/retry")
def retry_request(request_id: int) -> dict:
    """The backend agent was interrupted; queue the approved request again."""
    return _set_request(request_id, "approved", "working")


@app.post("/api/requests/{request_id}/done")
def finish_request(request_id: int, body: RequestDone) -> dict:
    return _set_request(request_id, "done", "working", body.version)


# ---------------------------------------------------------------- feed

class MessageIn(BaseModel):
    sender: str
    kind: str = "chat"
    text: str
    data: dict[str, Any] = {}


@app.get("/api/messages")
def list_messages(after: int = 0, limit: int = 300) -> list[dict]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM messages WHERE id > ? ORDER BY id DESC LIMIT ?", (after, limit)
        ).fetchall()
    return [{**dict(r), "data": json.loads(r["data"])} for r in reversed(rows)]


@app.post("/api/messages")
def create_message(body: MessageIn) -> dict:
    with db() as conn:
        message_id = post_message(conn, body.sender, body.kind, body.text, body.data)
    return {"id": message_id}


# ---------------------------------------------------------------- tasks for agents

class TaskIn(BaseModel):
    agent: str  # "backend" or "frontend"
    text: str
    sender: str | None = None  # set when one agent messages the other (free-chat mode)


class TaskStatus(BaseModel):
    status: str  # open | working | done | failed


@app.post("/api/tasks")
def create_task(body: TaskIn) -> dict:
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO tasks (agent, text, created_at, updated_at, sender) VALUES (?, ?, ?, ?, ?)",
            (body.agent, body.text, now(), now(), body.sender),
        )
        if body.sender:
            post_message(conn, body.sender, "chat", body.text, {"task_id": cur.lastrowid, "to": body.agent})
        else:
            post_message(conn, f"human:{body.agent}", "task", body.text, {"task_id": cur.lastrowid})
    return {"id": cur.lastrowid}


@app.get("/api/tasks")
def list_tasks(agent: str | None = None, status: str | None = None) -> list[dict]:
    query, params = "SELECT * FROM tasks WHERE 1=1", []
    if agent:
        query, params = query + " AND agent = ?", [*params, agent]
    if status:
        query, params = query + " AND status = ?", [*params, status]
    with db() as conn:
        rows = conn.execute(query + " ORDER BY id", params).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/tasks/{task_id}/status")
def set_task_status(task_id: int, body: TaskStatus) -> dict:
    with db() as conn:
        conn.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?", (body.status, now(), task_id))
    return {"ok": True}


# ---------------------------------------------------------------- agent status

class AgentState(BaseModel):
    state: str  # idle | working | offline
    detail: str = ""
    version: int | None = None


@app.put("/api/agents/{name}")
def set_agent_state(name: str, body: AgentState) -> dict:
    with db() as conn:
        conn.execute(
            "INSERT INTO agents (name, state, detail, version, updated_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET state = excluded.state, detail = excluded.detail,"
            " version = excluded.version, updated_at = excluded.updated_at",
            (name, body.state, body.detail, body.version, now()),
        )
    return {"ok": True}


@app.get("/api/agents")
def list_agents() -> list[dict]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM agents ORDER BY name").fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- coordination mode

MODES = {
    "agentsync": "AgentSync: shared versioned contract, oasdiff, generated types",
    "chat": "Free chat: the agents message each other in plain words, no contract",
    "none": "No sync: each agent works alone",
}


class ModeIn(BaseModel):
    mode: str


def get_mode(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = 'mode'").fetchone()
    return row["value"] if row else "agentsync"


@app.get("/api/mode")
def read_mode() -> dict:
    with db() as conn:
        mode = get_mode(conn)
    return {"mode": mode, "description": MODES[mode]}


@app.put("/api/mode")
def write_mode(body: ModeIn) -> dict:
    if body.mode not in MODES:
        raise HTTPException(422, f"mode must be one of {sorted(MODES)}")
    with db() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('mode', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (body.mode,),
        )
    return {"mode": body.mode, "description": MODES[body.mode]}


# ---------------------------------------------------------------- scoreboard results

class ResultIn(BaseModel):
    at: str | None = None
    mode: str
    scenario: int
    passed: bool
    seconds: int = 0
    cost: float = 0
    agents: str = ""
    note: str = ""


@app.post("/api/results")
def add_result(body: ResultIn) -> dict:
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO results (at, mode, scenario, passed, seconds, cost, agents, note)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (body.at or now(), body.mode, body.scenario, int(body.passed), body.seconds,
             body.cost, body.agents, body.note),
        )
    return {"id": cur.lastrowid}


@app.get("/api/results")
def list_results() -> list[dict]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM results ORDER BY id").fetchall()
    return [{**dict(r), "passed": bool(r["passed"])} for r in rows]


@app.delete("/api/results")
def clear_results() -> dict:
    with db() as conn:
        conn.execute("DELETE FROM results")
    return {"ok": True}


# ---------------------------------------------------------------- admin

@app.post("/api/reset")
def reset() -> dict:
    """Back to only v1 in AgentSync mode, for repeatable demos and tests (scoreboard results stay)."""
    with db() as conn:
        conn.execute("DELETE FROM contracts")
        conn.execute("DELETE FROM proposals")
        conn.execute("DELETE FROM messages")
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM agents")
        conn.execute("DELETE FROM requests")
        conn.execute("DELETE FROM settings")
        conn.execute("DELETE FROM sqlite_sequence WHERE name != 'results'")
    init_db()
    return {"ok": True}
