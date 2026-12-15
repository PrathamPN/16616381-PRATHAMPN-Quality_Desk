from __future__ import annotations

import threading
import time

from fastapi import Depends, HTTPException, Request
from sqlite3 import Connection

from .db import connect, utcnow
from .security import hash_api_key, hash_token, new_session_token, verify_pin

SESSION_TTL_HOURS = 12
MAX_LOGIN_FAILURES = 5
LOGIN_WINDOW_SECONDS = 60

_failures: dict[str, list[float]] = {}
_failures_lock = threading.Lock()


def get_db(request: Request):
    # The dispatch gate gets a tight busy timeout: it must fail closed fast, never wait.
    path = request.url.path
    busy_timeout = 25 if path.startswith("/api/dispatch/check") else 5000
    conn: Connection = connect(request.app.state.db_path, busy_timeout_ms=busy_timeout)
    try:
        yield conn
    finally:
        conn.close()


def create_session(conn: Connection, user_id: int) -> tuple[str, str]:
    token = new_session_token()
    created = utcnow()
    expires = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + SESSION_TTL_HOURS * 3600)) + "Z"
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
        (hash_token(token), user_id, created, expires),
    )
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (created,))
    return token, expires


def login_user(conn: Connection, name: str, pin: str) -> dict:
    key = name.strip().lower()
    now = time.time()
    with _failures_lock:
        recent = [t for t in _failures.get(key, []) if now - t < LOGIN_WINDOW_SECONDS]
        _failures[key] = recent
        if len(recent) >= MAX_LOGIN_FAILURES:
            raise HTTPException(429, "Too many failed PIN attempts. Try again in a minute.")
    row = conn.execute(
        "SELECT id, name, role, pin_hash, active FROM users WHERE lower(name) = ?", (key,)
    ).fetchone()
    if not row or not row["active"] or not verify_pin(pin, row["pin_hash"]):
        with _failures_lock:
            _failures.setdefault(key, []).append(now)
        raise HTTPException(401, "Invalid name or PIN")
    with _failures_lock:
        _failures.pop(key, None)
    token, expires = create_session(conn, row["id"])
    return {
        "token": token,
        "expires_at": expires,
        "user": {"id": row["id"], "name": row["name"], "role": row["role"]},
    }


def bearer_token(request: Request) -> str | None:
    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    token = header[7:].strip()
    return token or None


def resolve_session_user(request: Request, conn: Connection) -> dict:
    token = bearer_token(request)
    if token is None:
        raise HTTPException(401, "Authentication required")
    row = conn.execute(
        """SELECT u.id, u.name, u.role, s.expires_at
           FROM sessions s JOIN users u ON u.id = s.user_id
           WHERE s.token_hash = ? AND u.active = 1""",
        (hash_token(token),),
    ).fetchone()
    if not row or row["expires_at"] < utcnow():
        raise HTTPException(401, "Session expired or invalid")
    return {"id": row["id"], "name": row["name"], "role": row["role"]}


def get_current_user(request: Request, conn: Connection = Depends(get_db)) -> dict:
    return resolve_session_user(request, conn)


def require_roles(*roles: str):
    def dependency(user: dict = Depends(get_current_user)) -> dict:
        if roles and user["role"] not in roles:
            raise HTTPException(403, f"Role '{user['role']}' is not allowed for this action")
        return user

    return dependency


def get_dispatch_principal(request: Request, conn: Connection = Depends(get_db)) -> dict:
    """Accept either the read-only dispatch API key or a logged-in session."""
    api_key = request.headers.get("X-API-Key")
    if api_key:
        row = conn.execute(
            "SELECT label, role FROM api_keys WHERE key_hash = ? AND active = 1",
            (hash_api_key(api_key),),
        ).fetchone()
        if not row:
            raise HTTPException(401, "Invalid API key")
        return {"id": None, "name": row["label"], "role": row["role"]}
    return resolve_session_user(request, conn)
