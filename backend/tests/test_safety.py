from __future__ import annotations

import threading
import time

from backend.app import service
from backend.app.db import connect

INSPECTOR = {"name": "Deepa", "role": "inspector"}


def test_two_consecutive_scrap_quarantines_lot_and_existing_child(
    client, inspector, lead, quality, dispatch_headers
):
    split = client.post("/api/lots/LOT-901/split", json={"good_qty": 40}, headers=lead).json()
    child_id = split["children"][0]["lot_id"]

    first = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 25.028}, headers=inspector).json()
    assert first["auto_quarantine"]["triggered"] is False
    second = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 25.030}, headers=inspector).json()

    assert second["auto_quarantine"]["triggered"] is True
    assert "LOT-901" in second["auto_quarantine"]["affected_lots"]
    assert child_id in second["auto_quarantine"]["affected_lots"]
    assert client.get(f"/api/lots/{child_id}", headers=lead).json()["lot"]["quarantined"] is True

    denied = client.get(f"/api/dispatch/check/{child_id}", headers=dispatch_headers).json()
    assert denied["allowed"] is False
    assert denied["reason"] == "QUARANTINED"

    released = client.post(
        f"/api/lots/{child_id}/containment",
        json={"decision": "RELEASE", "note": "100% containment sort completed"},
        headers=quality,
    )
    assert released.status_code == 200, released.text
    assert released.json()["lot"]["status"] == "READY"

    allowed = client.get(f"/api/dispatch/check/{child_id}", headers=dispatch_headers).json()
    assert allowed["allowed"] is True

    dispatched = client.post(f"/api/lots/{child_id}/dispatch", json={}, headers=lead)
    assert dispatched.status_code == 200, dispatched.text
    after = client.get(f"/api/dispatch/check/{child_id}", headers=dispatch_headers).json()
    assert after["allowed"] is False
    assert after["reason"] == "STATUS_DISPATCHED"

    # The parent was not released by signing off the child.
    assert client.get("/api/lots/LOT-901", headers=lead).json()["lot"]["quarantined"] is True


def test_pass_resets_consecutive_scrap_streak(client, inspector):
    for measured in (25.028, 25.004, 25.030):
        body = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": measured}, headers=inspector).json()
        assert body["lot"]["quarantined"] is False
    final = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 25.032}, headers=inspector).json()
    assert final["auto_quarantine"]["triggered"] is True


def test_voided_reading_excluded_from_streak(client, inspector):
    first = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 25.028}, headers=inspector).json()
    insp_id = first["inspection"]["insp_id"]
    voided = client.post(
        f"/api/inspections/{insp_id}/void",
        json={"reason": "Transposed digits - actual reading 25.028 is a typo"},
        headers=inspector,
    )
    assert voided.status_code == 200
    second = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 25.030}, headers=inspector).json()
    assert second["lot"]["quarantined"] is False


def test_void_does_not_release_quarantine(client, inspector):
    first = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 25.028}, headers=inspector).json()
    client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 25.030}, headers=inspector)
    voided = client.post(
        f"/api/inspections/{first['inspection']['insp_id']}/void",
        json={"reason": "Probe misalignment, re-measured"},
        headers=inspector,
    ).json()
    assert "remains quarantined" in voided["quarantine_note"]
    assert client.get("/api/lots/LOT-901", headers=inspector).json()["lot"]["quarantined"] is True


def test_rework_cap_two_cycles_then_terminal_scrap(client, lead, quality, inspector, dispatch_headers):
    rw1 = client.post("/api/lots/LOT-901/split", json={"rework_qty": 3}, headers=lead).json()
    rw1_id = rw1["children"][0]["lot_id"]
    assert rw1["children"][0]["rework_cycle"] == 1

    rw2 = client.post(f"/api/lots/{rw1_id}/split", json={"rework_qty": 2}, headers=lead).json()
    rw2_id = rw2["children"][0]["lot_id"]
    assert rw2["children"][0]["rework_cycle"] == 2

    capped = client.post(f"/api/lots/{rw2_id}/split", json={"rework_qty": 1}, headers=lead)
    assert capped.status_code == 409
    assert "Rework cap" in capped.json()["detail"]

    forced = client.post(f"/api/lots/{rw2_id}/inspections", json={"measured_mm": 24.972}, headers=inspector).json()
    assert forced["classification"]["raw_classification"] == "REWORK"
    assert forced["classification"]["classification"] == "SCRAP"
    assert forced["classification"]["forced"] is True
    assert forced["lot"]["quarantined"] is True
    assert forced["lot"]["quarantine_terminal"] is True

    release = client.post(
        f"/api/lots/{rw2_id}/containment",
        json={"decision": "RELEASE", "note": "Manager wants to release"},
        headers=quality,
    )
    assert release.status_code == 409
    scrap = client.post(
        f"/api/lots/{rw2_id}/containment",
        json={"decision": "SCRAP", "note": "Rework cap exceeded - scrapped"},
        headers=quality,
    )
    assert scrap.status_code == 200
    assert scrap.json()["lot"]["status"] == "SCRAPPED"
    assert client.get(f"/api/dispatch/check/{rw2_id}", headers=dispatch_headers).json()["reason"] == "STATUS_SCRAPPED"


def test_final_inspection_failure_quarantines(client, lead, quality, dispatch_headers):
    failed = client.post("/api/lots/LOT-901/finalize", json={"result": "FAIL", "note": "CMM deviation"}, headers=quality)
    assert failed.status_code == 200
    assert failed.json()["lot"]["quarantined"] is True
    assert client.get("/api/dispatch/check/LOT-901", headers=dispatch_headers).json()["allowed"] is False
    # cannot PASS a quarantined lot
    assert client.post("/api/lots/LOT-901/finalize", json={"result": "PASS"}, headers=quality).status_code == 409


def test_dispatch_gate_fail_closed(client, quality, dispatch_headers):
    # no credentials / wrong key: never an ALLOW
    assert client.get("/api/dispatch/check/LOT-901").status_code == 401
    assert client.get("/api/dispatch/check/LOT-901", headers={"X-API-Key": "nope"}).status_code == 401

    unknown = client.get("/api/dispatch/check/LOT-999", headers=dispatch_headers).json()
    assert unknown["allowed"] is False and unknown["reason"] == "UNKNOWN_LOT"

    in_production = client.get("/api/dispatch/check/LOT-901", headers=dispatch_headers).json()
    assert in_production["allowed"] is False
    assert in_production["reason"] == "STATUS_IN_PRODUCTION"

    quarantined = client.get("/api/dispatch/check/LOT-902", headers=dispatch_headers).json()
    assert quarantined["allowed"] is False
    assert quarantined["reason"] == "QUARANTINED"

    assert client.post("/api/lots/LOT-901/finalize", json={"result": "PASS"}, headers=quality).status_code == 200
    ready = client.get("/api/dispatch/check/LOT-901", headers=dispatch_headers).json()
    assert ready["allowed"] is True and ready["reason"] == "VERIFIED_GOOD"

    assert client.post("/api/lots/LOT-901/dispatch", json={}, headers=quality).status_code == 200
    gone = client.get("/api/dispatch/check/LOT-901", headers=dispatch_headers).json()
    assert gone["allowed"] is False and gone["reason"] == "STATUS_DISPATCHED"


def test_dispatch_check_latency_under_write_load(client, quality, dispatch_headers, app):
    db_path = app.state.db_path
    assert client.post("/api/lots/LOT-901/finalize", json={"result": "PASS"}, headers=quality).status_code == 200

    writer_done = threading.Event()
    writer_errors: list[BaseException] = []

    def writer():
        conn = connect(db_path)
        try:
            for _ in range(30):
                service.record_inspection(
                    conn, lot_id="LOT-901", measured_mm=25.004, actor=INSPECTOR
                )
                time.sleep(0.003)
        except BaseException as exc:  # noqa: BLE001
            writer_errors.append(exc)
        finally:
            writer_done.set()
            conn.close()

    thread = threading.Thread(target=writer, daemon=True)
    thread.start()
    latencies: list[float] = []
    read_conn = connect(db_path, busy_timeout_ms=25)
    try:
        while not writer_done.is_set() and len(latencies) < 200:
            result = service.dispatch_check(read_conn, "LOT-901")
            assert result["allowed"] is True, result
            latencies.append(result["latency_ms"])
    finally:
        read_conn.close()
        thread.join(timeout=30)

    assert not writer_errors, writer_errors
    assert latencies, "no dispatch checks ran while the writer was active"
    assert max(latencies) < 50, f"dispatch check exceeded 50 ms: {max(latencies)}"
