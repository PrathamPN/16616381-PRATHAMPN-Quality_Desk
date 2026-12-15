from __future__ import annotations

import sqlite3
import time
from typing import Any

from fastapi import HTTPException

from .audit import record_audit
from .classification import classify_inspection, validate_measurement
from .db import utcnow, write_tx

REWORK_CAP = 2
TERMINAL_LOT_STATUSES = ("DISPATCHED", "SCRAPPED")
QUARANTINE_BLOCKING_STATUSES = ("DISPATCHED", "SCRAPPED")
MIN_REASON_LENGTH = 5
REWORK_TERMINAL_REASON = "Rework cap exceeded: terminal scrap required"


# ----------------------------------------------------------------------------- helpers
def _row(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def _lot_dict(row: sqlite3.Row | None) -> dict | None:
    data = _row(row)
    if data is None:
        return None
    for key in ("quarantined", "quarantine_terminal"):
        if key in data:
            data[key] = bool(data[key])
    return data


def _lot_or_404(conn: sqlite3.Connection, lot_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM lots WHERE lot_id = ?", (lot_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"Lot '{lot_id}' not found")
    return row


def _spec_or_500(conn: sqlite3.Connection, part_no: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM part_specs WHERE part_no = ?", (part_no,)).fetchone()
    if row is None:
        raise HTTPException(500, f"Part specification '{part_no}' is missing")
    return row


def _require_reason(reason: str | None, field: str = "reason") -> str:
    text = (reason or "").strip()
    if len(text) < MIN_REASON_LENGTH:
        raise HTTPException(422, f"{field} must be at least {MIN_REASON_LENGTH} characters")
    return text


def _qty(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise HTTPException(422, f"{field} must be an integer")
    if value < 0:
        raise HTTPException(422, f"{field} cannot be negative")
    return value


def _ledger(conn: sqlite3.Connection, *, lot_id: str, kind: str, qty: int,
            actor: str, counterparty: str | None = None, note: str | None = None) -> None:
    conn.execute(
        "INSERT INTO ledger (lot_id, kind, qty, counterparty_lot, actor, ts, note) "
        "VALUES (?,?,?,?,?,?,?)",
        (lot_id, kind, qty, counterparty, actor, utcnow(), note),
    )


# ------------------------------------------------------------------------ conservation
def lot_conservation(conn: sqlite3.Connection, lot_id: str) -> dict:
    lot = conn.execute(
        "SELECT lot_id, origin_qty, qty, scrapped_qty, dispatched_qty FROM lots WHERE lot_id = ?",
        (lot_id,),
    ).fetchone()
    if lot is None:
        return {"ok": False, "lot_id": lot_id, "error": "unknown lot"}
    child = conn.execute(
        "SELECT COALESCE(SUM(origin_qty), 0) AS s FROM lots WHERE parent_lot = ?", (lot_id,)
    ).fetchone()["s"]
    total = lot["qty"] + lot["scrapped_qty"] + lot["dispatched_qty"] + child
    return {
        "ok": total == lot["origin_qty"],
        "lot_id": lot_id,
        "origin_qty": lot["origin_qty"],
        "in_process": lot["qty"],
        "scrapped": lot["scrapped_qty"],
        "dispatched": lot["dispatched_qty"],
        "children": child,
        "total": total,
        "delta": total - lot["origin_qty"],
    }


def assert_lot_conservation(conn: sqlite3.Connection, lot_id: str) -> None:
    result = lot_conservation(conn, lot_id)
    if not result["ok"]:
        raise HTTPException(
            409,
            f"Part conservation violated for {lot_id}: accounted {result.get('total')} "
            f"!= original {result.get('origin_qty')}",
        )


def conservation_report(conn: sqlite3.Connection) -> dict:
    rows = conn.execute(
        """SELECT l.lot_id, l.origin_qty, l.qty, l.scrapped_qty, l.dispatched_qty,
                  COALESCE((SELECT SUM(c.origin_qty) FROM lots c WHERE c.parent_lot = l.lot_id), 0) AS child_qty
           FROM lots l ORDER BY l.lot_id"""
    ).fetchall()
    issues = []
    for row in rows:
        total = row["qty"] + row["scrapped_qty"] + row["dispatched_qty"] + row["child_qty"]
        if total != row["origin_qty"]:
            issues.append({**dict(row), "total": total, "delta": total - row["origin_qty"]})
    return {"ok": not issues, "lots_checked": len(rows), "issues": issues}


# ------------------------------------------------------------------------------- lots
def create_lot(conn: sqlite3.Connection, *, lot_id: str, part_no: str, machine: str | None,
               qty: int, actor: dict) -> dict:
    lot_id = (lot_id or "").strip()
    if not lot_id or len(lot_id) > 64 or not all(c.isalnum() or c in "-_" for c in lot_id):
        raise HTTPException(422, "lot_id must be 1-64 chars of letters, digits, '-' or '_'")
    qty = _qty(qty, "qty")
    if qty <= 0:
        raise HTTPException(422, "qty must be greater than zero")
    now = utcnow()
    with write_tx(conn):
        if conn.execute("SELECT 1 FROM lots WHERE lot_id = ?", (lot_id,)).fetchone():
            raise HTTPException(409, f"Lot '{lot_id}' already exists")
        _spec_or_500(conn, part_no)
        conn.execute(
            """INSERT INTO lots (lot_id, parent_lot, root_lot, part_no, machine, origin_qty, qty,
               status, created_at, updated_at, created_by)
               VALUES (?, NULL, ?, ?, ?, ?, ?, 'IN_PRODUCTION', ?, ?, ?)""",
            (lot_id, lot_id, part_no, machine, qty, qty, now, now, actor["name"]),
        )
        record_audit(conn, actor=actor["name"], role=actor["role"], action="LOT_CREATED",
                     entity_type="lot", entity_id=lot_id,
                     details={"part_no": part_no, "machine": machine, "qty": qty})
        assert_lot_conservation(conn, lot_id)
    return _lot_dict(conn.execute("SELECT * FROM lots WHERE lot_id = ?", (lot_id,)).fetchone())


def _unique_child_id(conn: sqlite3.Connection, parent_id: str, suffix: str) -> str:
    base = f"{parent_id}-{suffix}"
    candidate = base
    n = 2
    while conn.execute("SELECT 1 FROM lots WHERE lot_id = ?", (candidate,)).fetchone():
        candidate = f"{base}-{n}"
        n += 1
    return candidate


def _insert_child(conn: sqlite3.Connection, *, parent: sqlite3.Row, child_id: str, qty: int,
                  status: str, rework_cycle: int, actor: dict, now: str) -> None:
    conn.execute(
        """INSERT INTO lots (lot_id, parent_lot, root_lot, part_no, machine, origin_qty, qty,
           status, rework_cycle, created_at, updated_at, created_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (child_id, parent["lot_id"], parent["root_lot"], parent["part_no"], parent["machine"],
         qty, qty, status, rework_cycle, now, now, actor["name"]),
    )


def split_lot(conn: sqlite3.Connection, *, lot_id: str, actor: dict, good_qty: int = 0,
              rework_qty: int = 0, scrap_qty: int = 0, note: str | None = None) -> dict:
    good_qty = _qty(good_qty, "good_qty")
    rework_qty = _qty(rework_qty, "rework_qty")
    scrap_qty = _qty(scrap_qty, "scrap_qty")
    total = good_qty + rework_qty + scrap_qty
    if total <= 0:
        raise HTTPException(422, "A split must move at least one part")

    with write_tx(conn):
        lot = _lot_or_404(conn, lot_id)  # re-read under the write lock
        if lot["status"] in TERMINAL_LOT_STATUSES:
            raise HTTPException(409, f"Lot is {lot['status']} and cannot be split")
        if lot["quarantined"]:
            raise HTTPException(409, "Quarantined lot cannot be split; resolve containment first")
        if total > lot["qty"]:
            raise HTTPException(
                409, f"Split of {total} exceeds available quantity {lot['qty']} in {lot_id}"
            )
        if rework_qty and lot["rework_cycle"] >= REWORK_CAP:
            raise HTTPException(
                409, f"Rework cap ({REWORK_CAP}) reached for {lot_id}; scrap or pass instead"
            )

        now = utcnow()
        created: list[str] = []
        if good_qty:
            child_id = _unique_child_id(conn, lot_id, "A")
            _insert_child(conn, parent=lot, child_id=child_id, qty=good_qty,
                          status="IN_PRODUCTION", rework_cycle=lot["rework_cycle"],
                          actor=actor, now=now)
            _ledger(conn, lot_id=lot_id, kind="SPLIT_GOOD", qty=good_qty,
                    actor=actor["name"], counterparty=child_id, note=note)
            created.append(child_id)
        if rework_qty:
            new_cycle = lot["rework_cycle"] + 1
            child_id = _unique_child_id(conn, lot_id, f"RW{new_cycle}")
            _insert_child(conn, parent=lot, child_id=child_id, qty=rework_qty,
                          status="REWORK", rework_cycle=new_cycle, actor=actor, now=now)
            _ledger(conn, lot_id=lot_id, kind="SPLIT_REWORK", qty=rework_qty,
                    actor=actor["name"], counterparty=child_id, note=note)
            created.append(child_id)
        if scrap_qty:
            _ledger(conn, lot_id=lot_id, kind="SCRAP", qty=scrap_qty,
                    actor=actor["name"], note=note)

        conn.execute(
            """UPDATE lots SET qty = qty - ?, scrapped_qty = scrapped_qty + ?, updated_at = ?
               WHERE lot_id = ?""",
            (total, scrap_qty, now, lot_id),
        )
        record_audit(
            conn, actor=actor["name"], role=actor["role"], action="LOT_SPLIT",
            entity_type="lot", entity_id=lot_id,
            details={"good_qty": good_qty, "rework_qty": rework_qty, "scrap_qty": scrap_qty,
                     "children": created, "note": note},
        )
        assert_lot_conservation(conn, lot_id)
        parent = _lot_dict(conn.execute("SELECT * FROM lots WHERE lot_id = ?", (lot_id,)).fetchone())

    return {
        "parent": parent,
        "children": [_lot_dict(conn.execute("SELECT * FROM lots WHERE lot_id = ?", (c,)).fetchone())
                      for c in created],
        "conservation": lot_conservation(conn, lot_id),
    }


# ------------------------------------------------------------------------- inspections
def _next_insp_id(conn: sqlite3.Connection) -> str:
    n = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM inspections").fetchone()["n"]
    return f"INSP-{n:06d}"


def record_inspection(conn: sqlite3.Connection, *, lot_id: str, measured_mm: float,
                      actor: dict, sample_no: int | None = None,
                      note: str | None = None) -> dict:
    try:
        measured = validate_measurement(measured_mm)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    with write_tx(conn):
        lot = _lot_or_404(conn, lot_id)
        if lot["status"] in TERMINAL_LOT_STATUSES:
            raise HTTPException(409, f"Lot is {lot['status']} and cannot be inspected")
        if lot["qty"] <= 0:
            raise HTTPException(409, "Lot holds no parts; nothing to inspect")
        spec = _spec_or_500(conn, lot["part_no"])
        result = classify_inspection(measured, spec, lot["rework_cycle"], REWORK_CAP)

        now = utcnow()
        insp_id = _next_insp_id(conn)
        conn.execute(
            """INSERT INTO inspections
               (insp_id, lot_id, sample_no, measured_mm, classification, raw_classification,
                forced, suspect, suspect_reason, inspector, ts, note)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (insp_id, lot_id, sample_no, result["measured_mm"], result["classification"],
             result["raw_classification"], int(result["forced"]),
             int(bool(result["suspect_reason"])), result["suspect_reason"],
             actor["name"], now, note),
        )

        quarantine: dict = {"triggered": False, "reason": None, "affected_lots": []}
        if result["forced"]:
            quarantine = _quarantine_in_tx(
                conn, lot_id,
                reason=f"{REWORK_TERMINAL_REASON} ({result['forced_reason']})",
                actor=actor, source="REWORK_CAP", terminal=True,
            )
        elif result["classification"] == "SCRAP" and not lot["quarantined"]:
            last_two = conn.execute(
                """SELECT classification FROM inspections
                   WHERE lot_id = ? AND is_voided = 0
                   ORDER BY ts DESC, id DESC LIMIT 2""",
                (lot_id,),
            ).fetchall()
            if len(last_two) == 2 and all(r["classification"] == "SCRAP" for r in last_two):
                quarantine = _quarantine_in_tx(
                    conn, lot_id, reason="Two consecutive SCRAP readings",
                    actor=actor, source="AUTO_2X_SCRAP",
                )

        record_audit(
            conn, actor=actor["name"], role=actor["role"], action="INSPECTION_RECORDED",
            entity_type="inspection", entity_id=insp_id,
            details={"lot_id": lot_id, "measured_mm": result["measured_mm"],
                     "classification": result["classification"],
                     "raw_classification": result["raw_classification"],
                     "forced": result["forced"], "suspect": bool(result["suspect_reason"]),
                     "quarantine": quarantine},
        )
        inspection = _row(conn.execute(
            "SELECT * FROM inspections WHERE insp_id = ?", (insp_id,)).fetchone())
        lot = _lot_or_404(conn, lot_id)

    return {
        "inspection": inspection,
        "classification": result,
        "auto_quarantine": quarantine,
        "lot": _lot_summary(lot),
    }


def void_inspection(conn: sqlite3.Connection, *, insp_id: str, reason: str,
                    actor: dict) -> dict:
    reason = _require_reason(reason, "Void reason")
    with write_tx(conn):
        row = conn.execute("SELECT * FROM inspections WHERE insp_id = ?", (insp_id,)).fetchone()
        if row is None:
            raise HTTPException(404, f"Inspection '{insp_id}' not found")
        if row["is_voided"]:
            raise HTTPException(409, "Inspection is already voided")
        now = utcnow()
        conn.execute(
            """UPDATE inspections SET is_voided = 1, void_reason = ?, voided_by = ?, voided_at = ?
               WHERE insp_id = ?""",
            (reason, actor["name"], now, insp_id),
        )
        lot = _lot_or_404(conn, row["lot_id"])
        record_audit(
            conn, actor=actor["name"], role=actor["role"], action="INSPECTION_VOIDED",
            entity_type="inspection", entity_id=insp_id,
            details={"lot_id": row["lot_id"], "measured_mm": row["measured_mm"],
                     "classification": row["classification"], "reason": reason,
                     "quarantined_at_time_of_void": bool(lot["quarantined"])},
        )
        updated = _row(conn.execute(
            "SELECT * FROM inspections WHERE insp_id = ?", (insp_id,)).fetchone())
    return {
        "inspection": updated,
        "quarantine_note": (
            "Lot remains quarantined; voiding does not release containment."
            if lot["quarantined"] else "Lot is not quarantined."
        ),
    }


# --------------------------------------------------------------------------- quarantine
def _quarantine_in_tx(conn: sqlite3.Connection, lot_id: str, *, reason: str, actor: dict,
                      source: str, terminal: bool = False) -> dict:
    rows = conn.execute(
        """WITH RECURSIVE tree(lot_id) AS (
             SELECT lot_id FROM lots WHERE lot_id = ?
             UNION ALL
             SELECT l.lot_id FROM lots l JOIN tree t ON l.parent_lot = t.lot_id
           )
           SELECT l.lot_id, l.status, l.quarantined FROM lots l
           WHERE l.lot_id IN (SELECT lot_id FROM tree)""",
        (lot_id,),
    ).fetchall()
    now = utcnow()
    affected: list[str] = []
    skipped: list[dict] = []
    for row in rows:
        if row["lot_id"] in QUARANTINE_BLOCKING_STATUSES:
            skipped.append({"lot_id": row["lot_id"], "reason": f"terminal status {row['status']}"})
            continue
        if row["quarantined"]:
            skipped.append({"lot_id": row["lot_id"], "reason": "already quarantined"})
            continue
        is_trigger = row["lot_id"] == lot_id
        conn.execute(
            """UPDATE lots SET quarantined = 1, quarantine_reason = ?, quarantine_terminal = ?,
               status_before_quarantine = status, status = 'QUARANTINED',
               quarantined_at = ?, updated_at = ?
               WHERE lot_id = ?""",
            (reason, int(terminal and is_trigger), now, now, row["lot_id"]),
        )
        affected.append(row["lot_id"])
    record_audit(
        conn, actor=actor["name"], role=actor["role"], action="QUARANTINE_SET",
        entity_type="lot", entity_id=lot_id,
        details={"reason": reason, "source": source, "terminal": terminal,
                 "affected_lots": affected, "skipped": skipped},
    )
    return {"triggered": bool(affected), "reason": reason, "source": source,
            "terminal": terminal, "affected_lots": affected, "skipped": skipped}


def quarantine_lot(conn: sqlite3.Connection, *, lot_id: str, reason: str, actor: dict) -> dict:
    reason = _require_reason(reason, "Quarantine reason")
    with write_tx(conn):
        lot = _lot_or_404(conn, lot_id)
        if lot["status"] in TERMINAL_LOT_STATUSES:
            raise HTTPException(409, f"Lot is {lot['status']} and cannot be quarantined")
        if lot["quarantined"]:
            raise HTTPException(409, "Lot is already quarantined")
        result = _quarantine_in_tx(conn, lot_id, reason=reason, actor=actor, source="MANUAL")
    return result


def sign_containment(conn: sqlite3.Connection, *, lot_id: str, decision: str,
                     note: str, actor: dict) -> dict:
    if decision not in ("RELEASE", "SCRAP"):
        raise HTTPException(422, "decision must be RELEASE or SCRAP")
    note = _require_reason(note, "Containment note")
    with write_tx(conn):
        lot = _lot_or_404(conn, lot_id)
        if not lot["quarantined"]:
            raise HTTPException(409, "Lot is not quarantined; nothing to contain")
        if decision == "RELEASE" and lot["quarantine_terminal"]:
            raise HTTPException(
                409, "Terminal quarantine (rework cap): only a SCRAP containment decision is allowed"
            )
        now = utcnow()
        if decision == "RELEASE":
            conn.execute(
                """UPDATE lots SET quarantined = 0, status = 'READY',
                   status_before_quarantine = NULL, containment_signed_by = ?,
                   containment_signed_at = ?, containment_note = ?, updated_at = ?
                   WHERE lot_id = ?""",
                (actor["name"], now, note, now, lot_id),
            )
        else:
            conn.execute(
                """UPDATE lots SET quarantined = 0, status = 'SCRAPPED',
                   qty = 0, scrapped_qty = scrapped_qty + qty,
                   containment_signed_by = ?, containment_signed_at = ?, containment_note = ?,
                   updated_at = ? WHERE lot_id = ?""",
                (actor["name"], now, note, now, lot_id),
            )
            if lot["qty"]:
                _ledger(conn, lot_id=lot_id, kind="SCRAP", qty=lot["qty"],
                        actor=actor["name"], note=f"Containment SCRAP: {note}")
        record_audit(
            conn, actor=actor["name"], role=actor["role"], action="CONTAINMENT_SIGNED",
            entity_type="lot", entity_id=lot_id,
            details={"decision": decision, "note": note, "qty": lot["qty"],
                     "previous_reason": lot["quarantine_reason"]},
        )
        assert_lot_conservation(conn, lot_id)
        updated = _lot_dict(conn.execute("SELECT * FROM lots WHERE lot_id = ?", (lot_id,)).fetchone())
    return {"lot": updated, "decision": decision}


# ---------------------------------------------------------------- finalize / dispatch
def finalize_lot(conn: sqlite3.Connection, *, lot_id: str, result: str, actor: dict,
                 note: str | None = None) -> dict:
    if result not in ("PASS", "FAIL"):
        raise HTTPException(422, "result must be PASS or FAIL")
    with write_tx(conn):
        lot = _lot_or_404(conn, lot_id)
        if lot["status"] in TERMINAL_LOT_STATUSES:
            raise HTTPException(409, f"Lot is {lot['status']} and cannot be finalized")
        if lot["quarantined"]:
            raise HTTPException(409, "Quarantined lot must be released by containment sign-off first")
        if result == "PASS":
            if lot["qty"] <= 0:
                raise HTTPException(409, "Lot holds no parts to finalize")
            conn.execute(
                "UPDATE lots SET status = 'READY', updated_at = ? WHERE lot_id = ?",
                (utcnow(), lot_id),
            )
            record_audit(conn, actor=actor["name"], role=actor["role"],
                         action="FINAL_INSPECTION_PASSED", entity_type="lot", entity_id=lot_id,
                         details={"note": note})
            quarantine = None
        else:
            quarantine = _quarantine_in_tx(
                conn, lot_id, reason="Final inspection failed", actor=actor,
                source="FINAL_INSPECTION_FAIL",
            )
            record_audit(conn, actor=actor["name"], role=actor["role"],
                         action="FINAL_INSPECTION_FAILED", entity_type="lot", entity_id=lot_id,
                         details={"note": note, "quarantine": quarantine})
        updated = _lot_dict(conn.execute("SELECT * FROM lots WHERE lot_id = ?", (lot_id,)).fetchone())
    return {"lot": updated, "result": result, "quarantine": quarantine}


def dispatch_lot(conn: sqlite3.Connection, *, lot_id: str, actor: dict,
                 note: str | None = None) -> dict:
    with write_tx(conn):
        lot = _lot_or_404(conn, lot_id)
        if lot["quarantined"]:
            raise HTTPException(409, "Quarantined lot cannot be dispatched")
        if lot["status"] != "READY":
            raise HTTPException(409, f"Lot is {lot['status']}; only READY lots can be dispatched")
        if lot["qty"] <= 0:
            raise HTTPException(409, "Lot holds no parts to dispatch")
        now = utcnow()
        conn.execute(
            """UPDATE lots SET dispatched_qty = dispatched_qty + qty, qty = 0,
               status = 'DISPATCHED', updated_at = ? WHERE lot_id = ?""",
            (now, lot_id),
        )
        _ledger(conn, lot_id=lot_id, kind="DISPATCH", qty=lot["qty"],
                actor=actor["name"], note=note)
        record_audit(conn, actor=actor["name"], role=actor["role"], action="LOT_DISPATCHED",
                     entity_type="lot", entity_id=lot_id, details={"qty": lot["qty"], "note": note})
        assert_lot_conservation(conn, lot_id)
        updated = _lot_dict(conn.execute("SELECT * FROM lots WHERE lot_id = ?", (lot_id,)).fetchone())
    return {"lot": updated}


def dispatch_check(conn: sqlite3.Connection, lot_id: str) -> dict:
    """Fail-closed, read-only dispatch gate. Any doubt denies."""
    started = time.perf_counter()
    allowed = False
    reason = "STATE_UNAVAILABLE"
    status: str | None = None
    try:
        row = conn.execute(
            "SELECT status, quarantined, qty FROM lots WHERE lot_id = ?", (lot_id,)
        ).fetchone()
        if row is None:
            reason = "UNKNOWN_LOT"
        else:
            status = row["status"]
            if row["quarantined"]:
                reason = "QUARANTINED"
            elif status != "READY":
                reason = f"STATUS_{status}"
            elif row["qty"] <= 0:
                reason = "NO_QUANTITY"
            else:
                allowed = True
                reason = "VERIFIED_GOOD"
    except Exception:  # noqa: BLE001 - fail closed on absolutely anything
        allowed = False
        reason = "STATE_UNAVAILABLE"
    latency = (time.perf_counter() - started) * 1000
    return {
        "lot_id": lot_id,
        "allowed": allowed,
        "decision": "ALLOW" if allowed else "DENY",
        "reason": reason,
        "lot_status": status,
        "latency_ms": round(latency, 3),
        "server_ts": utcnow(),
    }


# ----------------------------------------------------------------------------- read API
def _lot_summary(lot: sqlite3.Row | dict) -> dict:
    d = dict(lot)
    return {
        "lot_id": d["lot_id"],
        "parent_lot": d["parent_lot"],
        "part_no": d["part_no"],
        "machine": d["machine"],
        "status": d["status"],
        "qty": d["qty"],
        "origin_qty": d["origin_qty"],
        "scrapped_qty": d["scrapped_qty"],
        "dispatched_qty": d["dispatched_qty"],
        "rework_cycle": d["rework_cycle"],
        "quarantined": bool(d["quarantined"]),
        "quarantine_reason": d["quarantine_reason"],
        "quarantine_terminal": bool(d["quarantine_terminal"]),
        "containment_signed_by": d["containment_signed_by"],
        "updated_at": d["updated_at"],
    }


def list_lots(conn: sqlite3.Connection, *, status: str | None = None,
              quarantined: bool | None = None, search: str | None = None) -> list[dict]:
    sql = "SELECT * FROM lots WHERE 1=1"
    params: list[Any] = []
    if status:
        sql += " AND status = ?"
        params.append(status)
    if quarantined is not None:
        sql += " AND quarantined = ?"
        params.append(int(quarantined))
    if search:
        sql += " AND (lot_id LIKE ? OR part_no LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%"])
    sql += " ORDER BY created_at DESC, lot_id"
    return [_lot_summary(r) for r in conn.execute(sql, params).fetchall()]


def lot_detail(conn: sqlite3.Connection, lot_id: str) -> dict:
    lot = _lot_or_404(conn, lot_id)
    inspections = [dict(r) for r in conn.execute(
        "SELECT * FROM inspections WHERE lot_id = ? ORDER BY id DESC", (lot_id,)
    ).fetchall()]
    children = [_lot_summary(r) for r in conn.execute(
        "SELECT * FROM lots WHERE parent_lot = ? ORDER BY created_at, lot_id", (lot_id,)
    ).fetchall()]
    ledger = [dict(r) for r in conn.execute(
        "SELECT * FROM ledger WHERE lot_id = ? ORDER BY id DESC LIMIT 50", (lot_id,)
    ).fetchall()]
    audits = [dict(r) for r in conn.execute(
        "SELECT id, ts, actor, role, action, entity_type, entity_id, details FROM audit_log "
        "WHERE entity_id = ? ORDER BY id DESC LIMIT 20", (lot_id,)
    ).fetchall()]
    spec = _row(conn.execute(
        "SELECT * FROM part_specs WHERE part_no = ?", (lot["part_no"],)
    ).fetchone())
    return {
        "lot": _lot_summary(lot) | {
            "root_lot": lot["root_lot"], "status_before_quarantine": lot["status_before_quarantine"],
            "quarantined_at": lot["quarantined_at"], "containment_signed_at": lot["containment_signed_at"],
            "containment_note": lot["containment_note"], "created_at": lot["created_at"],
            "created_by": lot["created_by"],
        },
        "spec": spec,
        "inspections": inspections,
        "children": children,
        "ledger": ledger,
        "audit": audits,
        "conservation": lot_conservation(conn, lot_id),
    }


def genealogy(conn: sqlite3.Connection, lot_id: str) -> dict:
    lot = _lot_or_404(conn, lot_id)
    rows = conn.execute(
        "SELECT * FROM lots WHERE root_lot = ? ORDER BY created_at, lot_id", (lot["root_lot"],)
    ).fetchall()
    nodes: dict[str, dict] = {}
    for row in rows:
        summary = _lot_summary(row)
        summary["children"] = []
        nodes[row["lot_id"]] = summary
    root = None
    for row in rows:
        node = nodes[row["lot_id"]]
        if row["parent_lot"] and row["parent_lot"] in nodes:
            nodes[row["parent_lot"]]["children"].append(node)
        elif row["parent_lot"] is None:
            root = node
    return {"root_lot": lot["root_lot"], "tree": root}


def dashboard_summary(conn: sqlite3.Connection) -> dict:
    counts = {r["status"]: r["n"] for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM lots GROUP BY status"
    ).fetchall()}
    quarantined = [_lot_summary(r) for r in conn.execute(
        "SELECT * FROM lots WHERE quarantined = 1 ORDER BY quarantined_at DESC LIMIT 20"
    ).fetchall()]
    recent_inspections = [dict(r) for r in conn.execute(
        """SELECT i.*, l.part_no FROM inspections i JOIN lots l ON l.lot_id = i.lot_id
           ORDER BY i.id DESC LIMIT 8"""
    ).fetchall()]
    recent_audit = [dict(r) for r in conn.execute(
        "SELECT id, ts, actor, role, action, entity_type, entity_id, details "
        "FROM audit_log ORDER BY id DESC LIMIT 8"
    ).fetchall()]
    active_parts = conn.execute(
        "SELECT COALESCE(SUM(qty), 0) AS n FROM lots WHERE status NOT IN ('DISPATCHED','SCRAPPED')"
    ).fetchone()["n"]
    conservation = conservation_report(conn)
    return {
        "status_counts": counts,
        "quarantined_lots": quarantined,
        "recent_inspections": recent_inspections,
        "recent_audit": recent_audit,
        "active_parts": active_parts,
        "conservation_ok": conservation["ok"],
        "conservation_issues": conservation["issues"],
        "server_ts": utcnow(),
    }
