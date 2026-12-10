"""SQLite persistence layer.

Design notes
------------
* Every analytical output keeps `model_version` and `source_version` so a result can
  always be traced back to the data and model that produced it (provenance requirement).
* `decisions` is append-only: the audit trail of what a human did, and why, is the
  part an auditor actually cares about.
* This module is small on purpose. Moving to PostgreSQL means changing `connect()`
  and the DDL dialect; no route or service code changes.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "adapttwin.db"
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS plant (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT, location TEXT, segment TEXT,
    window_start TEXT, window_end TEXT, days INTEGER,
    provenance TEXT, provenance_note TEXT,
    meta_json TEXT
);
CREATE TABLE IF NOT EXISTS assets (
    code TEXT PRIMARY KEY,
    name TEXT, family TEXT, line TEXT,
    ideal_cycle_s REAL, planned_min_per_shift INTEGER,
    commissioned TEXT, criticality TEXT, downtime_cost_per_hour_inr INTEGER,
    status TEXT DEFAULT 'running'
);
CREATE TABLE IF NOT EXISTS shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_code TEXT, production_date TEXT, shift TEXT,
    planned_minutes INTEGER, downtime_minutes INTEGER,
    downtime_reasons TEXT, units_produced INTEGER, units_rejected INTEGER,
    ideal_cycle_s REAL, operator_note TEXT, recorded_by TEXT,
    UNIQUE(asset_code, production_date, shift)
);
CREATE TABLE IF NOT EXISTS telemetry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_code TEXT, recorded_at TEXT, shift TEXT,
    load_context REAL, metric TEXT, value REAL
);
CREATE TABLE IF NOT EXISTS faults (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_code TEXT, detected_at TEXT, component TEXT,
    severity TEXT, repair_minutes INTEGER, observable_lead_hours REAL
);
CREATE TABLE IF NOT EXISTS interventions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_code TEXT, kind TEXT, at TEXT, description TEXT,
    downtime_min INTEGER, restored_health_to REAL
);
-- ---------------------------------------------------------------- model layer
CREATE TABLE IF NOT EXISTS model_versions (
    id TEXT PRIMARY KEY,
    name TEXT, family TEXT, artifact TEXT,
    trained_at TEXT, dataset TEXT, metrics_json TEXT, notes TEXT
);
-- ---------------------------------------------------------------- decisions
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_code TEXT, created_at TEXT, horizon_hours INTEGER,
    risk REAL, band TEXT, reason TEXT, evidence_json TEXT,
    model_version TEXT, state TEXT DEFAULT 'open', source TEXT DEFAULT 'live',
    acknowledged_by TEXT, acknowledged_at TEXT,
    closed_reason TEXT, closed_at TEXT,
    UNIQUE(asset_code, created_at, horizon_hours)
);
CREATE TABLE IF NOT EXISTS work_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_code TEXT, alert_id INTEGER, kind TEXT,
    title TEXT, detail TEXT,
    priority TEXT, status TEXT DEFAULT 'open',
    created_at TEXT, due_at TEXT, closed_at TEXT,
    owner TEXT, outcome TEXT, downtime_avoided_min INTEGER
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity TEXT, entity_id TEXT, action TEXT, actor TEXT,
    rationale TEXT, evidence_json TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS scenarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, asset_code TEXT, params_json TEXT, result_json TEXT,
    baseline_json TEXT, created_at TEXT, created_by TEXT
);
CREATE TABLE IF NOT EXISTS data_imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT, kind TEXT, rows_in INTEGER, rows_accepted INTEGER,
    rows_flagged INTEGER, checksum TEXT, created_at TEXT,
    verdict TEXT, report_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_tel ON telemetry(asset_code, recorded_at);
CREATE INDEX IF NOT EXISTS idx_sh ON shifts(asset_code, production_date);
"""


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with _lock, connect() as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def query(sql: str, params: tuple = ()) -> list[dict]:
    with _lock, connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def query_one(sql: str, params: tuple = ()) -> dict | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: tuple = ()) -> int:
    with _lock, connect() as conn:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid


def executemany(sql: str, rows: list[tuple]) -> None:
    with _lock, connect() as conn:
        conn.executemany(sql, rows)
        conn.commit()


def log_decision(entity: str, entity_id, action: str, actor: str, rationale: str = "",
                 evidence: dict | None = None) -> int:
    return execute(
        "INSERT INTO decisions (entity, entity_id, action, actor, rationale, evidence_json, created_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (entity, str(entity_id), action, actor or "Supervisor", rationale,
         json.dumps(evidence or {}), now()))
