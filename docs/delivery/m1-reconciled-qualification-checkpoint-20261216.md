# M1 reconciled candidate qualification checkpoint — 2026-12-16

Product: `84cf95cf2627e9a20445de7d711b01fbd247c5b2`, tree `a797a1a2b1f75a9a4ded18e28c63ae7abd3e076a`.
Migration subtree: `f30415a27aabe975b55d6dfaf4029280b4283d3b`; 357 active migrations, six legacy SQL archive files (not replayed).
The product ref is unchanged. This checkpoint is harness-only, NOT an M1 certification.

## Run evidence
- 49831392501: 79 passed, 1 failed and 1 skipped; missing PostgREST binary. No other observed failures. Corrected harness pins v16.6 by checksum and allows only loopback in isolated network namespace.
- 49832356935: PASS: corrected focused run reports 81 passed, zero failures or skips, one warning, exact commit/tree verified and no issues in structured result. PostgREST 16.6 confirmed. This is not M1 certification.
- 49832580554: failed before replay because recursive inventory also counted six archived SQL files.
- 49832831775: workflow syntax failure during inventory correction; no jobs run.
- 49832892869: corrected exact-active migration replay launched; pending verdict. Real registered source identity gate uses exact product and tree. Disposable DB only.

## S2
The staged S2 workflow and preflight are pinned to the same product and tree, same registered fixture and full migration subtree. No simulated development ref. Bash syntax checked locally. Do not promote until focused and migration verdicts are reviewed. Apply staged S2 files onto the current evidence tip (which now contains the migration inventory correction); do not reset the registered ref. S2 still must prove the four-to-five verified outcome ranking shift in a single workspace and replay stability.

## Open code-health reconciliation
A static audit identified legacy tests carried in the reconciliation that target the old pace contract:
- `backend/tests/services/test_objective_verified_pace.py` calls the old five-argument function; the canonical function requires explicit workspace and source rows and rejects advisory or unconfirmed targets as achieved evidence. It must not be reintroduced through compatibility shims that bypass the canonical receipt join. Rebase equivalent assertions on the current receipt-backed fixture, and retain negative controls for advice, approval, scope, readback timing and currency.
- `backend/tests/db/test_nexus_decision_genome_chain_pg.py` fresh_shortfall still uses a legacy target shape without platform definition confirmation or dated kind, expects `measuredVsTarget` and `behind_target`. Current contract uses a confirmed dated target, `verifiedProgress.datedOutcome`, `below_target`, and receipt-backed, business-effective-date evidence. Update the actual PostgreSQL scenario to construct a valid confirmed target, approved receipt/source and current revision linkage, then assert a single same-workspace successor, action-order improvement and unchanged credit/revision on replay. Do not simply change field names or bypass the join.
- Current `test_m1_dated_receipt_pace.py` exercises canonical receipt-backed date and scheduler mechanics, included in the focused run. It is not a replacement for the full signed-in and PostgreSQL acceptance proofs.

No runtime test was executed for the legacy test mismatch by this static audit. Keep code-health open and retest after a legitimate fix. If product/test files change, pin the new product commit/tree and renew same-build evidence rather than combining evidence from different candidates.

## Certification hold
Core, Nexus, Voice, Front, integrated Freshservice and CRM original journeys, AUTO-1–6 and mandatory historical evaluation/independent evidence review remain gated; no paid model evaluations authorized. No production migrations, deploys, feature enablement, or new autonomy expansion.
