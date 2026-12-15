# Decisions

## Summary

**What works**
- Full inspection workflow with automatic PASS / REWORK / SCRAP classification for the three
  Unit-2 parts, including a fail-safe for band gaps and an advisory typo flag.
- Lot splitting into good / rework children plus scrap disposition, with strict part-count
  conservation checked inside every write transaction (also proven under concurrent splits).
- Two-cycle rework cap with forced terminal SCRAP on the third failure.
- Two-consecutive-SCRAP auto-quarantine that propagates to existing child lots, plus
  final-inspection failure and manual quarantine.
- Reasoned measurement voiding with append-only history; voided readings are excluded from
  streaks and never release a hold.
- Quality-Head-only containment sign-off (release after 100 % sort, or scrap).
- Fail-closed dispatch gate measured at well under 50 ms, including under concurrent writes.
- Role-based PIN login, hashed PINs/tokens/API key, hash-chained audit log, React UI served
  on port 8080.

**What partly works**
- Quarantine release is per lot. A manager must sign off each held child; there is no
  "release whole lineage" bulk action.
- The typo heuristic is advisory and deliberately simple (deviation envelope). It flags
  obvious keying errors but is not a statistical outlier test.
- The audit log is tamper-evident, not externally immutable (it lives in the same SQLite file).

**What I did not do**
- No PDF shipping labels, no ERP integration, no part-level serial tracking.
- No user administration UI (demo users are seeded).
- No merge-back of rework children into their parent.
- No Docker/Compose file (optional in the brief; native run is documented).
- No Git commits or pushes - the user asked to handle those personally.

---

## ADR-1: SQLite (WAL) instead of a client/server database

- **Decision:** One SQLite database file, WAL journal, `BEGIN IMMEDIATE` write transactions,
  short-lived read connections with a 25 ms busy timeout on the dispatch path.
- **Alternatives:** PostgreSQL, MySQL, in-memory store with snapshots.
- **Why:** Single-plant LAN deployment, no external service to install, and serialized writers
  make the conservation invariant straightforward to enforce under the write lock. WAL lets the
  dispatch gate read while inspections write.
- **Revisit if:** multiple backend processes/nodes are needed, or write contention becomes
  measurable. The service layer is SQL-only and portable.

## ADR-2: Quarantine propagates downward to all non-terminal descendants

- **Decision:** When a lot is quarantined, every descendant that is not already dispatched or
  scrapped is held too, including READY children. Release is per lot, Quality Head only.
- **Alternatives:** hold only the triggering lot; hold only unverified children; auto-ship
  already-verified children (Sanjay's request).
- **Why:** Zero-escape quality policy wins over convenience: "already verified" cannot be
  re-proven after a containment event. Sanjay still gets a path to ship - a signed 100 %
  containment sort releases the specific child. Dispatched lots are untouched.
- **Revisit if:** the plant defines a formal pre-containment snapshot that proves a child was
  packed and verified before the trigger timestamp.

## ADR-3: Voiding a reading never releases a quarantine

- **Decision:** A void marks the row (reason ≥ 5 chars, actor, timestamp) and excludes it from
  the consecutive-SCRAP streak. It does not change lot hold state.
- **Alternatives:** auto-release when the only triggering reading is voided; inspector-only
  silent deletion.
- **Why:** Vikram's "never silently erase" rule. A typo is remediated quickly, but release stays
  a conscious manager decision. Deletion would destroy the evidence trail.
- **Revisit if:** managers want a one-click "void + release if no other evidence" flow with
  explicit dual confirmation.

## ADR-4: Sample readings do not dispose lots

- **Decision:** Inspections are evidence. A single SCRAP reading does not scrap a lot; scrap
  quantity leaves a lot only through a split disposition or a containment SCRAP decision. Two
  consecutive SCRAP readings quarantine it.
- **Alternatives:** auto-scrap the whole lot on any SCRAP; auto-scrap after two readings.
- **Why:** A sample is not the population, and the brief only mandates quarantine after two
  consecutive SCRAPs. Explicit dispositions keep the quantity ledger exact and auditable.
- **Revisit if:** the plant requires automatic full-lot scrap; that would be a policy toggle.

## ADR-5: Rework cap enforced at two gates

- **Decision:** (a) A lot at cycle 2 cannot create another rework child. (b) A REWORK
  classification on a cycle-2 lot is recorded as forced SCRAP and puts the lot in a terminal
  quarantine that can only be scrapped, never released.
- **Alternatives:** reject the reading entirely; auto-dispose the lot on the reading.
- **Why:** The brief says "after 2 failed reworks, force SCRAP". Recording the forced reading
  preserves evidence, and terminal quarantine blocks dispatch immediately without silently
  discarding parts on one sample. The manager's SCRAP sign-off completes the disposition.
- **Revisit if:** forced scrap should automatically write off the whole lot quantity.

## ADR-6: Dispatch gate is a point read with precomputed block flags

- **Decision:** `GET /api/dispatch/check/{lot_id}` reads one row by primary key
  (`status, quarantined, qty`), wraps everything in try/except, and returns DENY on any
  exception. Authentication is either the read-only API key or a session. No joins, no writes,
  no audit insert on the hot path.
- **Alternatives:** compute lineage state per request; log every gate call; cache in memory.
- **Why:** Prakash requires < 50 ms and fail-closed. A single indexed row read in WAL mode is
  sub-millisecond; quarantine state is materialized at trigger time, so the gate cannot miss a
  held ancestor. Caching would add staleness risk - the opposite of fail-closed.
- **Revisit if:** the gate must also check external systems (ERP hold flags) - then use a
  bounded-timeout lookup that still denies on timeout.

## ADR-7: Auth model - PIN users + one read-only dispatch key

- **Decision:** Named users authenticate with PIN (PBKDF2-SHA256, 120k iterations); the server
  issues a random 12 h bearer token stored as SHA-256. The dispatch scanner uses
  `X-API-Key`; only its SHA-256 is stored. Login is rate-limited (5 failures/minute/name).
- **Alternatives:** JWT, basic auth, per-user API keys, plant SSO.
- **Why:** Matches the brief's PIN model, avoids token-forgery surface (opaque DB-backed
  sessions are revocable), and keeps the gate PC simple. No cookies means no CSRF surface.
- **Revisit if:** integration with plant identity/SSO is required; PINs must then be rotated
  and managed centrally.

## ADR-8: React SPA served by FastAPI on one port

- **Decision:** Vite builds into `backend/static`; FastAPI serves assets and an SPA fallback on
  port 8080. Vite dev server (5173) proxies `/api` for development.
- **Alternatives:** separate frontend server, server-rendered templates.
- **Why:** The brief wants the application on :8080 and local-only. One process, one port, no
  CORS in production, simple start command.
- **Revisit if:** CDN/edge hosting or independent frontend deployments are needed.

## ADR-9: Hash-chained audit log

- **Decision:** Each audit entry stores the previous hash and
  `SHA-256(prev | canonical payload)`. A verify endpoint/UI re-walks the chain.
- **Alternatives:** plain table, external log service, signed entries.
- **Why:** Tamper-evident with zero infrastructure, and it directly supports the "no silent
  erasure" requirement. Hash chain detects edits/deletions after the fact.
- **Revisit if:** entries must be legally non-repudiable - then sign with a plant key and
  ship to an append-only external store.

## ADR-10: Rework children are first-class lots (no merge-back)

- **Decision:** A rework child is a normal lot with `rework_cycle = parent + 1`; it is
  re-inspected, split, scrapped or dispatched like any lot. Parts never merge back.
- **Alternatives:** return the rework quantity to the parent after rework.
- **Why:** Merge-back complicates conservation and hides genealogy. Keeping the child visible
  makes the two-cycle cap and the ledger trivially auditable.
- **Revisit if:** the shop floor needs automatic reconciliation into the original lot.

---

## Where the AI was wrong and how I caught it

The AI-assisted build produced several wrong turns; the test suite and the running UI caught
them:

1. **Async `HTTPBearer` misuse.** The first auth implementation called `HTTPBearer(...)`
   directly. In the installed Starlette version its `__call__` is async, so the code got a
   coroutine and crashed with `'coroutine' object has no attribute 'scheme'`. *Caught by the
   first pytest run (17 failures).* Fixed by parsing the `Authorization` header explicitly.
2. **Wrong expectation about a band gap.** A test asserted that 24.9845 mm classifies as
   SCRAP, but 3-decimal rounding puts it inside the REWORK band - the assertion was wrong,
   not the classifier. *Caught by pytest.* Replaced with a spec that actually has a gap,
   which verifies the fail-safe fallback deterministically.
3. **SQLite integers leaking into the API.** `quarantined` was returned as `1` instead of
   `true`. *Caught by an assertion in the final-inspection test.* Fixed by normalizing lot
   booleans at the service boundary.
4. **Test app not running its lifespan.** A concurrency test opened the DB directly and got
   `no such table: lots`. *Caught by pytest.* Fixed by initializing the test database in the
   fixture (the lifespan seed is idempotent).
5. **Miscounted expected lots.** A conservation test expected 4 lots after creating only one
   child. *Caught by pytest.* Corrected the assertion to the real invariant (conservation OK,
   lots checked ≥ 3).
6. **Initial over-generalization of the quarantine rule.** The first draft held every
   descendant without discussion; the Vikram/Sanjay conflict forced an explicit decision
   (ADR-2) and a documented release path rather than an implicit policy.
