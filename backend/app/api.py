from __future__ import annotations

import math
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

from . import service
from .audit import record_audit, verify_audit_chain
from .db import utcnow
from .deps import (
    get_current_user,
    get_db,
    get_dispatch_principal,
    login_user,
    require_roles,
)
from .security import hash_token

router = APIRouter(prefix="/api")


# ------------------------------------------------------------------------- request models
class LoginIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    pin: str = Field(min_length=1, max_length=32)


class CreateLotIn(BaseModel):
    lot_id: str = Field(min_length=1, max_length=64)
    part_no: str = Field(min_length=1, max_length=40)
    machine: str | None = Field(default=None, max_length=40)
    qty: int = Field(gt=0, le=100_000)


class InspectionIn(BaseModel):
    measured_mm: float
    sample_no: int | None = Field(default=None, ge=1, le=1_000_000)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("measured_mm")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("measured_mm must be a finite number")
        return value


class SplitIn(BaseModel):
    good_qty: int = Field(default=0, ge=0)
    rework_qty: int = Field(default=0, ge=0)
    scrap_qty: int = Field(default=0, ge=0)
    note: str | None = Field(default=None, max_length=500)


class VoidIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


class QuarantineIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


class ContainmentIn(BaseModel):
    decision: Literal["RELEASE", "SCRAP"]
    note: str = Field(min_length=5, max_length=500)


class FinalizeIn(BaseModel):
    result: Literal["PASS", "FAIL"]
    note: str | None = Field(default=None, max_length=500)


class DispatchIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


# ---------------------------------------------------------------------------------- misc
@router.get("/health")
def health():
    return {"status": "ok", "service": "Quality Inspection & Scrap Containment Desk",
            "version": "1.0.0", "server_ts": utcnow()}


@router.get("/users")
def list_users(conn=Depends(get_db)):
    rows = conn.execute("SELECT id, name, role FROM users WHERE active = 1 ORDER BY id").fetchall()
    return [dict(r) for r in rows]


@router.get("/specs")
def list_specs(conn=Depends(get_db), user=Depends(get_current_user)):
    return [dict(r) for r in conn.execute("SELECT * FROM part_specs ORDER BY part_no").fetchall()]


# --------------------------------------------------------------------------------- auth
@router.post("/auth/login")
def login(payload: LoginIn, conn=Depends(get_db)):
    result = login_user(conn, payload.name, payload.pin)
    record_audit(conn, actor=result["user"]["name"], role=result["user"]["role"],
                 action="LOGIN", entity_type="user", entity_id=str(result["user"]["id"]))
    return result


@router.get("/auth/me")
def me(user=Depends(get_current_user)):
    return {"user": user}


@router.post("/auth/logout")
def logout(request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(header[7:]),))
    record_audit(conn, actor=user["name"], role=user["role"], action="LOGOUT",
                 entity_type="user", entity_id=str(user["id"]))
    return {"ok": True}


# ---------------------------------------------------------------------------------- lots
@router.get("/lots")
def get_lots(status: str | None = None, quarantined: bool | None = None,
             search: str | None = None, conn=Depends(get_db), user=Depends(get_current_user)):
    return service.list_lots(conn, status=status, quarantined=quarantined, search=search)


@router.post("/lots", status_code=201)
def post_lot(payload: CreateLotIn,
             user=Depends(require_roles("production_lead", "quality_head")),
             conn=Depends(get_db)):
    return service.create_lot(conn, lot_id=payload.lot_id, part_no=payload.part_no,
                              machine=payload.machine, qty=payload.qty, actor=user)


@router.get("/lots/{lot_id}")
def get_lot(lot_id: str, conn=Depends(get_db), user=Depends(get_current_user)):
    return service.lot_detail(conn, lot_id)


@router.get("/lots/{lot_id}/genealogy")
def get_genealogy(lot_id: str, conn=Depends(get_db), user=Depends(get_current_user)):
    return service.genealogy(conn, lot_id)


@router.post("/lots/{lot_id}/inspections", status_code=201)
def post_inspection(lot_id: str, payload: InspectionIn,
                    user=Depends(require_roles("inspector", "quality_head")),
                    conn=Depends(get_db)):
    return service.record_inspection(conn, lot_id=lot_id, measured_mm=payload.measured_mm,
                                     actor=user, sample_no=payload.sample_no, note=payload.note)


@router.get("/inspections")
def get_inspections(lot_id: str | None = None, limit: int = Query(default=50, ge=1, le=500),
                    conn=Depends(get_db), user=Depends(get_current_user)):
    if lot_id:
        rows = conn.execute(
            "SELECT * FROM inspections WHERE lot_id = ? ORDER BY id DESC LIMIT ?", (lot_id, limit)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM inspections ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


@router.post("/inspections/{insp_id}/void")
def post_void(insp_id: str, payload: VoidIn,
              user=Depends(require_roles("inspector", "quality_head")),
              conn=Depends(get_db)):
    return service.void_inspection(conn, insp_id=insp_id, reason=payload.reason, actor=user)


@router.post("/lots/{lot_id}/split")
def post_split(lot_id: str, payload: SplitIn,
               user=Depends(require_roles("production_lead", "quality_head")),
               conn=Depends(get_db)):
    return service.split_lot(conn, lot_id=lot_id, actor=user, good_qty=payload.good_qty,
                             rework_qty=payload.rework_qty, scrap_qty=payload.scrap_qty,
                             note=payload.note)


@router.post("/lots/{lot_id}/quarantine")
def post_quarantine(lot_id: str, payload: QuarantineIn,
                    user=Depends(require_roles("inspector", "quality_head")),
                    conn=Depends(get_db)):
    return service.quarantine_lot(conn, lot_id=lot_id, reason=payload.reason, actor=user)


@router.post("/lots/{lot_id}/containment")
def post_containment(lot_id: str, payload: ContainmentIn,
                     user=Depends(require_roles("quality_head")), conn=Depends(get_db)):
    return service.sign_containment(conn, lot_id=lot_id, decision=payload.decision,
                                    note=payload.note, actor=user)


@router.post("/lots/{lot_id}/finalize")
def post_finalize(lot_id: str, payload: FinalizeIn,
                  user=Depends(require_roles("production_lead", "quality_head")),
                  conn=Depends(get_db)):
    return service.finalize_lot(conn, lot_id=lot_id, result=payload.result, actor=user,
                                note=payload.note)


@router.post("/lots/{lot_id}/dispatch")
def post_dispatch(lot_id: str, payload: DispatchIn,
                  user=Depends(require_roles("production_lead", "quality_head")),
                  conn=Depends(get_db)):
    return service.dispatch_lot(conn, lot_id=lot_id, actor=user, note=payload.note)


# ------------------------------------------------------------------------ dispatch gate
@router.get("/dispatch/check/{lot_id}")
def get_dispatch_check(lot_id: str, principal=Depends(get_dispatch_principal),
                       conn=Depends(get_db)):
    return service.dispatch_check(conn, lot_id)


# --------------------------------------------------------------------------------- audit
@router.get("/audit")
def get_audit(limit: int = Query(default=100, ge=1, le=1000),
              user=Depends(require_roles("quality_head")), conn=Depends(get_db)):
    rows = conn.execute(
        "SELECT id, ts, actor, role, action, entity_type, entity_id, details, prev_hash, hash "
        "FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(r) for r in rows]


@router.get("/admin/conservation")
def get_conservation(user=Depends(require_roles("quality_head")), conn=Depends(get_db)):
    return service.conservation_report(conn)


@router.get("/admin/audit/verify")
def get_audit_verify(user=Depends(require_roles("quality_head")), conn=Depends(get_db)):
    return verify_audit_chain(conn)


@router.get("/dashboard/summary")
def get_dashboard(conn=Depends(get_db), user=Depends(get_current_user)):
    return service.dashboard_summary(conn)
