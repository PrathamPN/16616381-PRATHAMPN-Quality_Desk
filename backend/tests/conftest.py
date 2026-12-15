from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app.db import connect, init_db, seed
from backend.app.main import create_app

TEST_DISPATCH_KEY = "test-dispatch-key"


@pytest.fixture()
def app(tmp_path):
    application = create_app(tmp_path / "qi_test.db", dispatch_api_key=TEST_DISPATCH_KEY)
    # Initialize eagerly so tests that use the DB directly (no TestClient lifespan) work.
    conn = connect(application.state.db_path)
    try:
        init_db(conn)
        seed(conn, TEST_DISPATCH_KEY)
    finally:
        conn.close()
    return application


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def _login(client: TestClient, name: str, pin: str) -> dict:
    response = client.post("/api/auth/login", json={"name": name, "pin": pin})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture()
def inspector(client):
    return _login(client, "Deepa", "1111")


@pytest.fixture()
def lead(client):
    return _login(client, "Sanjay", "2222")


@pytest.fixture()
def quality(client):
    return _login(client, "Vikram", "3333")


@pytest.fixture()
def dispatch_headers():
    return {"X-API-Key": TEST_DISPATCH_KEY}
