from __future__ import annotations


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_login_roles_and_bad_pin(client):
    assert client.post("/api/auth/login", json={"name": "Deepa", "pin": "1111"}).json()["user"]["role"] == "inspector"
    assert client.post("/api/auth/login", json={"name": "Sanjay", "pin": "2222"}).json()["user"]["role"] == "production_lead"
    assert client.post("/api/auth/login", json={"name": "Vikram", "pin": "3333"}).json()["user"]["role"] == "quality_head"
    assert client.post("/api/auth/login", json={"name": "Deepa", "pin": "9999"}).status_code == 401
    assert client.post("/api/auth/login", json={"name": "Nobody", "pin": "1111"}).status_code == 401


def test_me_and_logout(client, inspector):
    me = client.get("/api/auth/me", headers=inspector)
    assert me.status_code == 200
    assert me.json()["user"]["name"] == "Deepa"
    assert client.post("/api/auth/logout", headers=inspector).status_code == 200
    assert client.get("/api/auth/me", headers=inspector).status_code == 401


def test_inspection_classification_through_api(client, inspector):
    pass_r = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 25.004}, headers=inspector)
    assert pass_r.status_code == 201, pass_r.text
    assert pass_r.json()["inspection"]["classification"] == "PASS"

    rework_r = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 24.972}, headers=inspector)
    assert rework_r.json()["inspection"]["classification"] == "REWORK"

    scrap_r = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 25.028}, headers=inspector)
    assert scrap_r.json()["inspection"]["classification"] == "SCRAP"
    # only one consecutive scrap so far
    assert scrap_r.json()["lot"]["quarantined"] is False
    assert client.get("/api/lots/LOT-901", headers=inspector).json()["lot"]["quarantined"] is False


def test_typo_flagged_and_quarantines_after_second_scrap(client, inspector):
    client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 25.028}, headers=inspector)
    typo = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 250.04}, headers=inspector)
    body = typo.json()
    assert body["inspection"]["classification"] == "SCRAP"
    assert body["inspection"]["suspect"] == 1
    assert body["auto_quarantine"]["triggered"] is True
    assert body["lot"]["quarantined"] is True


def test_role_enforcement(client, inspector, lead, quality):
    # inspector cannot split or finalize
    assert client.post("/api/lots/LOT-901/split", json={"good_qty": 5}, headers=inspector).status_code == 403
    assert client.post("/api/lots/LOT-901/finalize", json={"result": "PASS"}, headers=inspector).status_code == 403
    # production lead cannot sign containment or void readings
    assert client.post("/api/lots/LOT-902/containment", json={"decision": "RELEASE", "note": "x" * 10}, headers=lead).status_code == 403
    # quality head can split
    assert client.post("/api/lots/LOT-901/split", json={"good_qty": 5}, headers=quality).status_code == 200
    # no session at all
    assert client.get("/api/lots").status_code == 401


def test_void_requires_reason_and_is_audited(client, inspector, quality):
    first = client.post("/api/lots/LOT-901/inspections", json={"measured_mm": 25.028}, headers=inspector).json()
    insp_id = first["inspection"]["insp_id"]

    too_short = client.post(f"/api/inspections/{insp_id}/void", json={"reason": "oops"}, headers=inspector)
    assert too_short.status_code == 422

    ok = client.post(f"/api/inspections/{insp_id}/void",
                     json={"reason": "Fat-fingered 250.04 instead of 25.004"}, headers=inspector)
    assert ok.status_code == 200, ok.text
    assert ok.json()["inspection"]["is_voided"] == 1
    assert ok.json()["inspection"]["void_reason"].startswith("Fat-fingered")

    again = client.post(f"/api/inspections/{insp_id}/void", json={"reason": "duplicate"}, headers=inspector)
    assert again.status_code == 409

    audit = client.get("/api/audit", headers=quality).json()
    assert any(entry["action"] == "INSPECTION_VOIDED" for entry in audit)


def test_split_conservation(client, lead):
    response = client.post("/api/lots/LOT-901/split",
                           json={"good_qty": 40, "rework_qty": 3, "scrap_qty": 2}, headers=lead)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["parent"]["qty"] == 55
    assert body["parent"]["scrapped_qty"] == 2
    assert len(body["children"]) == 2
    child_ids = [c["lot_id"] for c in body["children"]]
    assert any(cid.endswith("-A") for cid in child_ids)
    assert any("-RW1" in cid for cid in child_ids)
    assert body["conservation"]["ok"] is True
    assert body["conservation"]["total"] == 100

    # cannot split more than what is left
    over = client.post("/api/lots/LOT-901/split", json={"good_qty": 56}, headers=lead)
    assert over.status_code == 409

    detail = client.get("/api/lots/LOT-901", headers=lead).json()
    assert detail["conservation"]["ok"] is True
    assert detail["conservation"]["children"] == 43
    assert detail["conservation"]["in_process"] == 55
    assert detail["conservation"]["scrapped"] == 2
