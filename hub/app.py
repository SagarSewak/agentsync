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
    return version


@app.post("/api/proposals")
def create_proposal(body: ProposalIn) -> dict:
    with db() as conn:
        current = latest_row(conn)
        if body.base_version != current["version"]:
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
            accept(conn, proposal_id)
        row = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
    return proposal_out(row)


@app.get("/api/proposals")
def list_proposals() -> list[dict]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM proposals ORDER BY id DESC").fetchall()
    return [proposal_out(r) for r in rows]


# ---------------------------------------------------------------- admin

@app.post("/api/reset")
def reset() -> dict:
    """Back to only v1, for repeatable demos and tests."""
    with db() as conn:
        conn.execute("DELETE FROM contracts")
        conn.execute("DELETE FROM proposals")
    init_db()
    return {"ok": True}
