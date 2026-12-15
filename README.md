# Quality Inspection & Scrap Containment Desk

A single-plant quality terminal for Unit-2 precision components: record measurements and get an
automatic **PASS / REWORK / SCRAP** classification, split lots without ever creating or losing a
part, enforce a **two-cycle rework cap**, **auto-quarantine** a lot after two consecutive SCRAP
readings, **void** readings only with a reasoned audit trail, and gate dispatch **fail-closed**.

Backend: Python 3.12 · FastAPI · SQLite (WAL). Frontend: React 18 + Vite. One process on
**port 8080** serves both the API and the built SPA.

- Design: [DESIGN.md](DESIGN.md) · Assumptions: [ASSUMPTIONS.md](ASSUMPTIONS.md) · Decisions: [DECISIONS.md](DECISIONS.md) · AI prompt log: [PROMPTS.md](PROMPTS.md)

## Quick start (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
cd frontend
npm install
npm run build
cd ..
python run.py
```

## Quick start (macOS / Linux)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cd frontend && npm install && npm run build && cd ..
python run.py
```

Open **http://localhost:8080**. The SQLite database is created and seeded on first run
(`data/qi_desk.db`, git-ignored). Interactive API docs: http://localhost:8080/docs.

## Demo sign-in (PIN authentication)

| User | Role | PIN |
| --- | --- | --- |
| Deepa | inspector | `1111` |
| Sanjay | production_lead | `2222` |
| Vikram | quality_head | `3333` |
| Dispatch Scanner | read-only gate | API key (`X-API-Key`) |

These are demo credentials. Rotate them before any real deployment.

## Dispatch gate

The shipping-label PC calls the read-only endpoint with the dispatch API key:

```bash
curl -H "X-API-Key: unit2-dispatch-key" http://localhost:8080/api/dispatch/check/LOT-901
```

```json
{
  "lot_id": "LOT-901",
  "allowed": false,
  "decision": "DENY",
  "reason": "STATUS_IN_PRODUCTION",
  "lot_status": "IN_PRODUCTION",
  "latency_ms": 0.21,
  "server_ts": "..."
}
```

`ALLOW` requires: lot exists **and** is not quarantined **and** `status = READY` **and**
`qty > 0`. Anything else - unknown lot, hold, wrong status, database lock, unexpected error -
is a DENY. The key is `DISPATCH_API_KEY` when set, otherwise the demo key above.

## Run the tests

```powershell
pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

48 tests cover classification bands, split conservation (including concurrent splits), the
rework cap, consecutive-SCRAP quarantine and child propagation, void rules, the role matrix,
and the fail-closed dispatch gate with its < 50 ms budget under write load.

## What the app enforces

- **Part conservation, always:** for every lot,
  `qty + scrapped + dispatched + Σ(children origin) = origin`. Every mutation runs in a
  `BEGIN IMMEDIATE` transaction that re-validates the invariant before COMMIT.
- **Rework cap of 2:** a cycle-2 lot cannot spawn another rework child; a REWORK reading on it
  is forced to SCRAP and terminally quarantined.
- **Two consecutive SCRAP readings** quarantine the lot and all its non-terminal descendants.
- **Measurement voiding** is append-only: mandatory reason (≥ 5 chars), actor, timestamp, audit
  entry. Voided rows never count toward the streak and never release an existing quarantine.
- **Containment release** is Quality Head only (100 % sort sign-off) and is per lot.
- **Fail-closed dispatch:** any error path returns `allowed: false`.
- **Role-based PIN auth** with hashed PINs (PBKDF2-SHA256), hashed session tokens, and a hashed
  dispatch API key.
- **Tamper-evident audit log:** SHA-256 hash chain, verifiable from the UI/API.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `QI_DB_PATH` | `data/qi_desk.db` | SQLite database location |
| `DISPATCH_API_KEY` | `unit2-dispatch-key` (demo) | Read-only dispatch gate key; only its SHA-256 is stored |

Copy `.env.example` to `.env` to set them locally. `.env` and any key material are git-ignored;
only `.env.example` (with placeholders) is committed. `run.py` loads `.env` if python-dotenv is
available.

## Project layout

```
backend/
  app/
    api.py             HTTP routes + request models
    service.py         domain rules: splits, inspections, quarantine, containment, dispatch
    classification.py  PASS/REWORK/SCRAP bands + typo heuristic
    db.py              schema, connection, seed data, write transactions
    deps.py            session/API-key authentication and role guards
    audit.py           hash-chained audit log + verification
    security.py        PBKDF2 PIN hashing, token/key hashing
    main.py            app factory, static SPA serving, timing header
  tests/               pytest suite
  requirements*.txt
frontend/              React + Vite source (build output goes to backend/static)
run.py                 starts uvicorn on 0.0.0.0:8080
```

The pre-existing file named `tests` in the repository root is an exported session log that was
already present; it is untouched. Pytest files live in `backend/tests/`.
