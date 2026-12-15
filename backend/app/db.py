from __future__ import annotations

import contextlib
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = ROOT_DIR / "data" / "qi_desk.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  role TEXT NOT NULL CHECK (role IN ('inspector','production_lead','quality_head')),
  pin_hash TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_keys (
  key_hash TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'dispatch',
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS part_specs (
  part_no TEXT PRIMARY KEY,
  description TEXT NOT NULL,
  dimension TEXT NOT NULL,
  nominal REAL NOT NULL,
  tol_plus REAL NOT NULL,
  tol_minus REAL NOT NULL,
  pass_min REAL NOT NULL,
  pass_max REAL NOT NULL,
  rework_min REAL NOT NULL,
  rework_max REAL NOT NULL,
  scrap_below REAL NOT NULL,
  scrap_above REAL NOT NULL,
  unit TEXT NOT NULL DEFAULT 'mm'
);

CREATE TABLE IF NOT EXISTS lots (
  lot_id TEXT PRIMARY KEY,
  parent_lot TEXT REFERENCES lots(lot_id),
  root_lot TEXT NOT NULL,
  part_no TEXT NOT NULL REFERENCES part_specs(part_no),
  machine TEXT,
  origin_qty INTEGER NOT NULL CHECK (origin_qty > 0),
  qty INTEGER NOT NULL CHECK (qty >= 0),
  scrapped_qty INTEGER NOT NULL DEFAULT 0 CHECK (scrapped_qty >= 0),
  dispatched_qty INTEGER NOT NULL DEFAULT 0 CHECK (dispatched_qty >= 0),
  status TEXT NOT NULL,
  rework_cycle INTEGER NOT NULL DEFAULT 0 CHECK (rework_cycle BETWEEN 0 AND 2),
  quarantined INTEGER NOT NULL DEFAULT 0,
  quarantine_reason TEXT,
  quarantine_terminal INTEGER NOT NULL DEFAULT 0,
  status_before_quarantine TEXT,
  quarantined_at TEXT,
  containment_signed_by TEXT,
  containment_signed_at TEXT,
  containment_note TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  created_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_lots_parent ON lots(parent_lot);
CREATE INDEX IF NOT EXISTS idx_lots_status ON lots(status);
CREATE INDEX IF NOT EXISTS idx_lots_quarantined ON lots(quarantined);
CREATE INDEX IF NOT EXISTS idx_lots_root ON lots(root_lot);

CREATE TABLE IF NOT EXISTS inspections (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  insp_id TEXT NOT NULL UNIQUE,
  lot_id TEXT NOT NULL REFERENCES lots(lot_id),
  sample_no INTEGER,
  measured_mm REAL NOT NULL,
  classification TEXT NOT NULL CHECK (classification IN ('PASS','REWORK','SCRAP')),
  raw_classification TEXT,
  forced INTEGER NOT NULL DEFAULT 0,
  suspect INTEGER NOT NULL DEFAULT 0,
  suspect_reason TEXT,
  inspector TEXT NOT NULL,
  ts TEXT NOT NULL,
  note TEXT,
  is_voided INTEGER NOT NULL DEFAULT 0,
  void_reason TEXT,
  voided_by TEXT,
  voided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_inspections_lot ON inspections(lot_id, is_voided, ts);

CREATE TABLE IF NOT EXISTS ledger (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lot_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  qty INTEGER NOT NULL,
  counterparty_lot TEXT,
  actor TEXT,
  ts TEXT NOT NULL,
  note TEXT
);
CREATE INDEX IF NOT EXISTS idx_ledger_lot ON ledger(lot_id);

CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  actor TEXT NOT NULL,
  role TEXT,
  action TEXT NOT NULL,
  entity_type TEXT,
  entity_id TEXT,
  details TEXT,
  prev_hash TEXT NOT NULL,
  hash TEXT NOT NULL
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def resolve_db_path(explicit: str | Path | None = None) -> Path:
    if explicit:
        return Path(explicit)
    env = os.environ.get("QI_DB_PATH")
    return Path(env) if env else DEFAULT_DB_PATH


def connect(db_path: str | Path | None = None, *, busy_timeout_ms: int = 5000) -> sqlite3.Connection:
    path = resolve_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(path),
        timeout=max(busy_timeout_ms, 1) / 1000.0,
        isolation_level=None,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.executescript(SCHEMA)


@contextlib.contextmanager
def write_tx(conn: sqlite3.Connection):
    """BEGIN IMMEDIATE serializes writers so invariants are checked under the write lock."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            conn.execute("ROLLBACK")
        raise


def seed(conn: sqlite3.Connection, dispatch_api_key: str | None = None) -> None:
    from .security import hash_api_key, hash_pin

    with write_tx(conn):
        if conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"] == 0:
            demo_users = [
                ("Deepa", "inspector", "1111"),
                ("Sanjay", "production_lead", "2222"),
                ("Vikram", "quality_head", "3333"),
            ]
            for name, role, pin in demo_users:
                conn.execute(
                    "INSERT INTO users (name, role, pin_hash) VALUES (?, ?, ?)",
                    (name, role, hash_pin(pin)),
                )

        if conn.execute("SELECT COUNT(*) AS n FROM part_specs").fetchone()["n"] == 0:
            specs = [
                # part_no, description, dimension, nominal, tol+, tol-, pass_min, pass_max,
                # rework_min, rework_max, scrap_below, scrap_above
                ("PN-20417", "Hydraulic Valve Body", "Bore Diameter", 25.000, 0.015, 0.015,
                 24.985, 25.015, 24.960, 24.984, 24.960, 25.015),
                ("PN-20533", "Drive Shaft Pinion", "Outer Diameter", 42.000, 0.020, 0.020,
                 41.980, 42.020, 42.021, 42.080, 41.980, 42.080),
                ("PN-20901", "Flange Housing", "Flatness", 0.000, 0.030, 0.000,
                 0.000, 0.030, 0.031, 0.060, 0.000, 0.060),
            ]
            conn.executemany(
                """INSERT INTO part_specs
                   (part_no, description, dimension, nominal, tol_plus, tol_minus,
                    pass_min, pass_max, rework_min, rework_max, scrap_below, scrap_above)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                specs,
            )

        if conn.execute("SELECT COUNT(*) AS n FROM api_keys").fetchone()["n"] == 0:
            key = dispatch_api_key or os.environ.get("DISPATCH_API_KEY") or "unit2-dispatch-key"
            conn.execute(
                "INSERT INTO api_keys (key_hash, label, role) VALUES (?, ?, 'dispatch')",
                (hash_api_key(key), "Unit-2 Dispatch Scanner"),
            )

        if conn.execute("SELECT COUNT(*) AS n FROM lots").fetchone()["n"] == 0:
            now = utcnow()
            conn.execute(
                """INSERT INTO lots (lot_id, parent_lot, root_lot, part_no, machine,
                   origin_qty, qty, status, created_at, updated_at, created_by)
                   VALUES ('LOT-901', NULL, 'LOT-901', 'PN-20417', 'M05', 100, 100,
                           'IN_PRODUCTION', ?, ?, 'seed')""",
                (now, now),
            )
            conn.execute(
                """INSERT INTO lots (lot_id, parent_lot, root_lot, part_no, machine,
                   origin_qty, qty, status, quarantined, quarantine_reason,
                   status_before_quarantine, quarantined_at, created_at, updated_at, created_by)
                   VALUES ('LOT-902', NULL, 'LOT-902', 'PN-20533', 'M09', 50, 50,
                           'QUARANTINED', 1,
                           'Incoming containment - awaiting 100% sort',
                           'IN_PRODUCTION', ?, ?, ?, 'seed')""",
                (now, now, now),
            )
