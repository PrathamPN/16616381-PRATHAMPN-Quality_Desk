# Quality Inspection & Scrap Containment Desk — Design

## 1. Goal & scope

A single-plant, LAN-only vertical slice that lets an inspector classify a measurement as
**PASS / REWORK / SCRAP**, split a lot into good / rework / scrap quantities without ever
creating or losing a part, enforces a **two-cycle rework cap**, auto-quarantines a lot after
**two consecutive SCRAP readings**, voids measurements only with a reasoned audit trail, and
exposes a **fail-closed dispatch gate**.

Scope is deliberately one process: inspection → disposition → containment → dispatch check.
No ERP, no label PDFs, no multi-plant sync. The safety invariants are real; the surrounding
workflow is a thin, usable slice.

## 2. Stakeholder conflicts and how they were resolved

| Conflict | Resolution |
| --- | --- |
| **Vikram**: two consecutive SCRAP readings must quarantine the *entire remaining lot*. **Sanjay**: a child sub-lot already verified and packed before the trigger should still ship. | Quarantine propagates **downward to every descendant that is not already dispatched or scrapped**, including READY children. Nothing leaves the dock automatically after a containment event. Sanjay is not ignored: the Quality Head can sign a 100 % containment sort for a specific child and release it to READY. | 
| **Sanjay**: inspectors fat-finger `250.04` instead of `25.004`. **Vikram**: readings must never be silently erased. | Readings are immutable. A reading can only be **voided** with a mandatory reason (≥ 5 chars), actor, and timestamp; the original row stays in the table and in the audit chain. Voided readings are excluded from the consecutive-SCRAP streak. A void **never** lifts an existing quarantine. Absurd readings are flagged `suspect` (advisory) so the inspector sees the typo hint. |
| **Vikram**: max 2 rework passes. **Conservation law**: rework parts still count. | `rework_cycle` is stored on every lot (0–2). A rework child increments it. A lot at cycle 2 cannot produce another rework child, and a REWORK reading on it is coerced to SCRAP and quarantined as terminal. Rework children are normal lots, so their parts remain in the conservation equation. |
| **Prakash**: dispatch check < 50 ms, fail-CLOSED. **Quality**: no ambiguous release. | The gate is a single indexed point read on precomputed lot columns (status, quarantined, qty) in SQLite WAL mode with a 25 ms busy timeout. Every error, timeout, unknown lot, or unexpected status returns `allowed: false`. No joins, no writes, no classification work on the read path. |

## 3. Architecture

```
React SPA (Vite build)  ──HTTP──►  FastAPI (uvicorn :8080)  ──►  SQLite (WAL, local file)
        │                              │
        └── served as static files ────┘
                                       ├── PIN sessions (opaque bearer tokens, hashed at rest)
                                       ├── dispatch API key (hashed at rest)
                                       └── append-only audit chain (SHA-256 hash chain)
```

- **Backend**: Python 3.12, FastAPI, stdlib `sqlite3` (no ORM), Pydantic v2.
- **Frontend**: React 18 + Vite, plain CSS, no UI framework.
- **Runtime**: one process on port 8080 serves both `/api/*` and the built SPA.
- **Storage**: `data/qi_desk.db` (git-ignored), WAL journal mode, foreign keys on.
- **Auth**: PIN → PBKDF2-SHA256 hash; login returns a random bearer token stored as SHA-256
  in `sessions` (12 h expiry). The dispatch scanner uses an `X-API-Key` header whose SHA-256
  is compared against `api_keys`.

## 4. Data model

| Table | Purpose / key columns |
| --- | --- |
| `users` | name, role (`inspector`, `production_lead`, `quality_head`), PBKDF2 PIN hash |
| `sessions` | hashed token, user, expiry |
| `api_keys` | hashed dispatch key, label, active |
| `part_specs` | pass/rework/scrap bands per part number, nominal and tolerance |
| `lots` | `lot_id` PK, `parent_lot` (genealogy), `root_lot`, part, machine, `origin_qty`, `qty` (currently held), `scrapped_qty`, `dispatched_qty`, `status`, `rework_cycle` 0–2, `quarantined`, `quarantine_reason`, `quarantine_terminal`, containment sign-off fields |
| `inspections` | immutable readings: measured value, classification, raw classification, forced flag, suspect flag/reason, inspector, ts; void metadata (`is_voided`, reason, by, at) |
| `ledger` | every quantity movement (split good, split rework, scrap, dispatch) for reconciliation |
| `audit_log` | append-only hash-chained event log (actor, role, action, entity, JSON details, prev_hash, hash) |

Lot genealogy is `parent_lot`. A production lot is a root (`root_lot = lot_id`); every split
creates real child lots, so the tree can be walked recursively in either direction.

Lot statuses: `IN_PRODUCTION → INSPECTION / REWORK / QUARANTINED / READY → DISPATCHED`,
plus terminal `SCRAPPED`. `READY` means "verified good, eligible for the dispatch gate".

## 5. Classification

Values are rounded to 0.001 mm before classification (the plant reads micrometers to 3 dp).

| Part | PASS | REWORK | SCRAP |
| --- | --- | --- | --- |
| PN-20417 (25.000 ± 0.015) | 24.985 – 25.015 | 24.960 – 24.984 | < 24.960 or > 25.015 |
| PN-20533 (42.000 ± 0.020) | 41.980 – 42.020 | 42.021 – 42.080 | < 41.980 or > 42.080 |
| PN-20901 flatness (0.000 – 0.030) | 0.000 – 0.030 | 0.031 – 0.060 | > 0.060 |

Any value that falls in a gap between bands (only possible through rounding edge cases)
classifies as **SCRAP** (fail-safe, never REWORK). Non-finite, negative, or absurd inputs
are rejected with 422 before any write.

**Suspect heuristic (advisory only):** a reading whose deviation from nominal exceeds a
generous envelope (e.g. `250.04` vs nominal 25.000) is flagged as a probable typo. It is
still classified and still counts toward quarantine; the flag only drives a UI warning and
the void-reason prompt. The heuristic never changes a classification by itself.

## 6. Part conservation under concurrency

Invariant, enforced for every lot `L` inside the same SQLite transaction that mutates it:

```
L.qty + L.scrapped_qty + L.dispatched_qty + Σ(direct children.origin_qty) == L.origin_qty
```

Because the equation holds for every node, it holds for the whole tree by induction: no
split, rework return, scrap disposition or dispatch can create or lose parts.

- All writes run in `BEGIN IMMEDIATE` transactions, so SQLite serializes writers; the lot row
  is re-read after the write lock is acquired (no lost updates from stale reads).
- Quantities are validated (`sum ≤ available`, non-negative integers, total > 0) before any
  insert; the invariant is re-checked before COMMIT and the transaction rolls back on failure.
- `ledger` records each movement for human reconciliation; `GET /api/admin/conservation`
  walks every lot and reports violations (should always be empty).
- Concurrent splits of the same lot therefore either succeed in a serial order or fail with
  409 "insufficient quantity" — never oversell the lot.

## 7. Quarantine & containment

Triggers: two consecutive non-voided SCRAP readings on a lot, final-inspection FAIL, forced
scrap from the rework cap, or a manual quarantine by inspector/quality head.

On trigger the lot **and all non-terminal descendants** are set to `quarantined = 1`,
`status = QUARANTINED`, the previous status is preserved for display, and the dispatch block
is materialized on each row. A child split off 30 minutes earlier is therefore held too.

Release is a Quality Head action only: `POST /api/lots/{id}/containment` with
`decision = RELEASE` (after a 100 % containment sort) sets the lot READY and clears the
block, or `decision = SCRAP` disposes the lot's remaining quantity. Terminal quarantines
(rework cap exceeded) can only be scrapped. Every decision is audited.

## 8. Measurement voiding

`POST /api/inspections/{id}/void` requires a reason of at least 5 non-space characters.
The reading row is never deleted or edited otherwise: the void adds `void_reason`,
`voided_by`, `voided_at` and an audit entry. The streak query filters `is_voided = 0`, so
voiding a typo can prevent a future trigger, but it cannot retroactively release a lot that
is already quarantined.

## 9. Dispatch gate (fail-closed)

`GET /api/dispatch/check/{lot_id}` (bearer session or `X-API-Key`).

**ALLOW** only if the lot exists, is not quarantined, has `status = READY`, and holds
`qty > 0`. Everything else is **DENY** with an explicit reason: `UNKNOWN_LOT`,
`QUARANTINED`, `STATUS_<status>`, `NO_QUANTITY`, `STATE_UNAVAILABLE`. The handler wraps the
entire check in try/except; any exception, lock timeout, or malformed row yields DENY.
Authentication failure yields 401 (also no ALLOW). The response includes the measured
latency and a server timestamp for the gate PC log.

Latency strategy: WAL (readers never wait for the writer), one primary-key lookup, only
precomputed columns, a per-request connection with `busy_timeout = 25 ms`, and no audit write
on the hot path for denials caused by unknown lots (successful/denied checks are not
persisted by default to keep the read path read-only).

## 10. Rework cap

`rework_cycle` counts completed rework passes. Splitting `rework_qty` from a cycle-0/1 lot
creates a cycle-1/2 rework child. From cycle 2: no further rework child (409), and a REWORK
classification is recorded as forced SCRAP with a terminal quarantine. The rework lot is a
first-class lot: it can be re-inspected, finalized, split, scrapped or dispatched.

## 11. Roles

| Action | inspector | production_lead | quality_head | dispatch key |
| --- | --- | --- | --- | --- |
| Record inspection | ✔ | – | ✔ | – |
| Void reading (reason) | ✔ | – | ✔ | – |
| Split / create lots | – | ✔ | ✔ | – |
| Manual quarantine | ✔ | – | ✔ | – |
| Containment sign-off | – | – | ✔ | – |
| Finalize / dispatch | – | ✔ | ✔ | – |
| Dispatch check | read | read | read | ✔ (read-only) |
| Audit log | – | – | ✔ | – |

All authorization is enforced server-side; the UI only hides actions.

## 12. API surface

`POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/logout`,
`GET /api/users`, `GET /api/specs`, `GET /api/lots`, `POST /api/lots`,
`GET /api/lots/{id}`, `GET /api/lots/{id}/genealogy`, `POST /api/lots/{id}/inspections`,
`GET /api/inspections`, `POST /api/inspections/{id}/void`, `POST /api/lots/{id}/split`,
`POST /api/lots/{id}/quarantine`, `POST /api/lots/{id}/containment`,
`POST /api/lots/{id}/finalize`, `POST /api/lots/{id}/dispatch`,
`GET /api/dispatch/check/{id}`, `GET /api/audit`, `GET /api/dashboard/summary`,
`GET /api/admin/conservation`, `GET /api/health`.

## 13. Testing

pytest + FastAPI TestClient against a temporary SQLite file per test:

- classification boundary tables for all three parts, gap/rounding behavior;
- split conservation (parent + children + scrap), over-split rejection, concurrent splits;
- rework cycle increments, cap enforcement, forced scrap;
- two consecutive SCRAP → quarantine, including an existing child sub-lot; PASS resets;
  voided readings excluded; void requires a reason and does not release;
- role matrix and PIN failures;
- dispatch gate denies unknown / quarantined / non-ready lots, allows only READY, and
  responds within the 50 ms budget under write load.

## 14. Explicit trade-offs / out of scope

- Sample readings are lot-level evidence; a single SCRAP sample does not dispose a lot.
  Disposition is explicit (split scrap, containment SCRAP) so quantities stay accounted.
- Containment sign-off releases a lot to READY; it is the manager's 100 % sort attestation.
- No part-level serial numbers, no merge-back of rework lots, no PDF labels, no user admin UI,
  no multi-process/multi-node deployment. SQLite serializes writers; that is the right trade
  for one plant LAN and keeps conservation trivially correct.
