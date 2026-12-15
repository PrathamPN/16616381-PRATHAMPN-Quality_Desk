# Assumptions

1. **Pre-existing `tests` file.** The repository already contained a file named `tests`
   (an exported session log with the assessment brief). It is user work and is preserved
   untouched. Because Windows cannot have a file and a folder with the same name, pytest
   tests live in `backend/tests/`.
2. **Stack.** The brief allows any stack. I use FastAPI + SQLite (stdlib `sqlite3`) on the
   backend and React + Vite on the frontend. Docker is optional and not used.
3. **Port 8080.** A single uvicorn process serves the API and the built React SPA on
   `0.0.0.0:8080`. Vite's dev server (5173) is only a development convenience.
4. **Demo credentials.** The brief lists Deepa/1111 (inspector), Sanjay/2222
   (production_lead), Vikram/3333 (quality_head). These are seeded for the demo. The
   dispatch scanner has no PIN; it authenticates with an API key
   (`unit2-dispatch-key` by default, overridable with `DISPATCH_API_KEY` in `.env`).
   Real deployments must rotate these.
5. **Tolerance interpretation.** The table's PASS band is nominal ± tolerance. The
   "reworkable range" column is taken literally as the REWORK band. Everything outside
   the reworkable range is SCRAP. The two ranges do not touch for PN-20417
   (24.984 vs 24.985); readings are rounded to 0.001 mm and any unmatched gap is SCRAP.
6. **Flatness.** PN-20901 is one-sided: negative flatness is invalid input, 0.000–0.030
   passes, 0.031–0.060 is lappable, above 0.060 scraps.
7. **Readings are samples, not dispositions.** A SCRAP reading quarantines only after two
   consecutive occurrences; it does not automatically scrap the whole lot. Scrap
   quantities are disposed explicitly through a split or a containment SCRAP decision,
   which keeps the conservation ledger exact.
8. **"Two consecutive"** means two consecutive *non-voided* readings for the same lot in
   timestamp order, regardless of sample number. A PASS or REWORK between them resets the
   streak. Voided readings are skipped entirely.
9. **Quarantine propagation is downward.** A containment event taints the lot and all its
   descendants, but not its ancestors or sibling lots, which remain independently
   inspectable. A child already dispatched is untouched; a child that is READY is held
   (sanitized only by Quality Head sign-off). This resolves the Vikram/Sanjay conflict in
   favor of zero escapes, with an explicit release path.
10. **Voiding is not release.** Voiding a typo removes it from the streak and is fully
    audited, but a quarantine it already triggered stays until containment sign-off.
11. **Rework cycle accounting.** A rework child is a new lot with `rework_cycle = parent + 1`.
    The cap is on rework passes, so cycle 2 is the last one. A REWORK reading on a cycle-2 lot
    is coerced to SCRAP and quarantines the lot as terminal (only SCRAP containment allowed).
12. **Auth model.** PINs identify named users; sessions are opaque bearer tokens valid for
    12 hours, stored hashed. PINs are hashed with PBKDF2-SHA256 (120k iterations). No
    cookies, no CSRF surface; the SPA keeps the token in localStorage.
13. **Dispatch API key.** Read-only. If `DISPATCH_API_KEY` is not set, a documented demo key
    is used so the app runs out of the box. `.env` files are git-ignored and `.env.example`
    contains no real secret.
14. **SQLite concurrency.** One process, WAL mode, `BEGIN IMMEDIATE` for writes. This is
    sufficient for a plant LAN vertical slice and makes conservation straightforward.
    Read-heavy dispatch checks use short-lived read connections with a 25 ms busy timeout.
15. **Audit retention.** The audit log is append-only and hash-chained in the same database;
    it is not an external immutable store. No retention policy is implemented.
16. **Time.** All server timestamps are UTC ISO-8601; the UI displays them in the browser
    locale. Sample production data uses the brief's dates only as illustrative seed data.
17. **No Docker.** The brief marks Docker optional; native Python/Node is used, so there is
    no Compose file.
18. **No Git commits or pushes.** The user explicitly said they will commit and push
    themselves, so the working tree is left with all files ready to review.
