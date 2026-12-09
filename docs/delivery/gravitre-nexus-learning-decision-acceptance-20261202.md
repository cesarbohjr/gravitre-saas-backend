# NEXUS-LEARN-001 decision reuse and rollback

This isolated candidate starts from the integrated preview `fd035f953f4609b08f0c84d2b770dd73c47e8ec1`. It adds a decision-reuse regression to the locked Nexus acceptance suite and keeps its existing six PostgreSQL transaction cases and provenance checks.

The new case runs the real outcome-verification and strategy-selection services and the real strategy state/history migrations on disposable PostgreSQL. Source-of-record data and later action rewards are synthetic. Five historical wins per route give equal decided evidence. A verified positive example makes the canonical application ledger prefer the learned route over the baseline despite a stale profile prior. The chosen route earns three of four predeclared synthetic rewards instead of one; those rewards are never fed to the learner. The test also excludes provider acceptance without independent verification and cross-tenant evidence, verifies replay is applied once, checks tenant and segment isolation of later reads, and checks a negative outcome and audited rollback.

The test initially failed on the unmodified preview at the rollback assertion: although the transaction restored the versioned weight to 1.0 and neutralized the historical event, the route remained preferred. Neutral audit rows still raised the exploration score and could influence ranking tie-breaks. Selection now counts decided wins and losses for those calculations while retaining neutral rows and raw sample counts for audit. No activation, threshold change, schema change or deployment is part of the candidate.

Run the focused check from `backend` with the locked acceptance dependencies and a private disposable PostgreSQL installation:

```sh
python -m pytest -q tests/db/test_nexus_verified_learning_decision_pg.py
```

The result covers bounded decision reuse and rollback, not provider readback, production ranking improvement, governed execution end to end, or customer or milestone certification.
