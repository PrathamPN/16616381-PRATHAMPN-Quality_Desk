from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

from backend.app import service
from backend.app.db import connect


def test_concurrent_splits_never_oversell(app):
    db_path = app.state.db_path
    actor = {"name": "Sanjay", "role": "production_lead"}

    def attempt(_):
        conn = connect(db_path)
        try:
            return service.split_lot(conn, lot_id="LOT-901", actor=actor, good_qty=60)
        except HTTPException as exc:
            return exc.status_code
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))

    assert len([r for r in results if isinstance(r, dict)]) == 1
    assert len([r for r in results if r == 409]) == 3

    conn = connect(db_path)
    try:
        parent = conn.execute("SELECT qty FROM lots WHERE lot_id = 'LOT-901'").fetchone()
        children = conn.execute(
            "SELECT COALESCE(SUM(origin_qty), 0) AS s FROM lots WHERE parent_lot = 'LOT-901'"
        ).fetchone()
        assert parent["qty"] == 40
        assert children["s"] == 60
        assert service.conservation_report(conn)["ok"] is True
    finally:
        conn.close()


def test_conservation_after_scrap_and_dispatch(client, lead, quality, inspector):
    split = client.post(
        "/api/lots/LOT-901/split", json={"good_qty": 40, "scrap_qty": 10}, headers=lead
    ).json()
    child_id = split["children"][0]["lot_id"]

    assert client.post(
        f"/api/lots/{child_id}/quarantine",
        json={"reason": "Suspected tool wear on M05"},
        headers=inspector,
    ).status_code == 200

    scrapped = client.post(
        f"/api/lots/{child_id}/containment",
        json={"decision": "SCRAP", "note": "100% sort: all 40 parts scrap"},
        headers=quality,
    )
    assert scrapped.status_code == 200

    assert client.post("/api/lots/LOT-901/finalize", json={"result": "PASS"}, headers=quality).status_code == 200
    assert client.post("/api/lots/LOT-901/dispatch", json={}, headers=lead).status_code == 200

    report = client.get("/api/admin/conservation", headers=quality).json()
    assert report["ok"] is True, report
    assert report["lots_checked"] >= 3

    chain = client.get("/api/admin/audit/verify", headers=quality).json()
    assert chain["ok"] is True, chain
    assert chain["checked"] > 0
