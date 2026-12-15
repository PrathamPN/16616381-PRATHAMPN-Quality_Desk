from __future__ import annotations

import json
import sqlite3

from .db import utcnow


def record_audit(
    conn: sqlite3.Connection,
    *,
    actor: str,
    role: str | None,
    action: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    details: dict | None = None,
) -> str:
    """Append an entry to the hash-chained audit log and return its hash.

    hash = sha256(prev_hash | canonical-json(payload)). Any later edit or deletion of an
    entry breaks the chain from that point on, which the verify_audit_chain helper detects.
    """
    previous = conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = previous["hash"] if previous else "GENESIS"
    ts = utcnow()
    payload = {
        "ts": ts,
        "actor": actor,
        "role": role,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "details": details or {},
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    digest = __import__("hashlib").sha256(f"{prev_hash}|{canonical}".encode("utf-8")).hexdigest()
    conn.execute(
        """INSERT INTO audit_log
           (ts, actor, role, action, entity_type, entity_id, details, prev_hash, hash)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            ts,
            actor,
            role,
            action,
            entity_type,
            entity_id,
            json.dumps(details or {}, sort_keys=True, default=str),
            prev_hash,
            digest,
        ),
    )
    return digest


def verify_audit_chain(conn: sqlite3.Connection) -> dict:
    import hashlib

    rows = conn.execute(
        "SELECT id, ts, actor, role, action, entity_type, entity_id, details, prev_hash, hash "
        "FROM audit_log ORDER BY id"
    ).fetchall()
    prev = "GENESIS"
    for row in rows:
        payload = {
            "ts": row["ts"],
            "actor": row["actor"],
            "role": row["role"],
            "action": row["action"],
            "entity_type": row["entity_type"],
            "entity_id": row["entity_id"],
            "details": json.loads(row["details"]) if row["details"] else {},
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        expected = hashlib.sha256(f"{prev}|{canonical}".encode("utf-8")).hexdigest()
        if row["prev_hash"] != prev or row["hash"] != expected:
            return {"ok": False, "broken_at": row["id"], "checked": len(rows)}
        prev = row["hash"]
    return {"ok": True, "broken_at": None, "checked": len(rows)}
