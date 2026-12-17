# M1 development reconciliation — offline checkpoint

**Disposition: HOLD / NOT CERTIFIED.** This is an engineering checkpoint, not
independent acceptance, and not a replacement for the registered harness.

## Identity and authoritative requirements

- Master Plan: `cb0e2e5dafe75a4332a978eb01ff7f8179a7935e`
- M1 acceptance checklist/gap ledger: `d6cf125af5a0ddc525f73cfa2d141ac33f1d3469`
- Development parent: `9b27fc3a06ab336d5fca56a5f330b8598001c34b`,
  tree `88f647482e40a6a403f841fe8274b840fc09a68e`
- Prior engineering candidate: `099f55e71b180e182ce0df0b9fc907db4c454947`,
  tree `14c4264b834b292e27544a91eb3cd8b81a19e8e0`
- Registered evidence harness: `3eefcad8bbb9006943283e88f1fa1e94d0ae61cf`
- Common comparison base: `59e9f19bf3e4ffeda5680dabac6c8ab16ccfa1f1`

The branches diverge: development changes 313 paths from the common base,
the engineering candidate changes 132, and 30 overlap. Trial three-way
application produced conflicts in the following 18 paths. The trial was
discarded; this checkpoint starts from the development tree, not an arbitrary
conflict resolution.

- backend/app/routers/goals.py
- backend/app/services/business_metrics_service.py
- backend/app/services/capability_availability.py
- backend/app/services/chat_connector_execution_service.py
- backend/app/services/gate_write_seal.py
- backend/app/services/objective_capability_composer.py
- backend/app/services/objective_outcome_receipts.py
- backend/app/services/play_outcome_measurement.py
- backend/app/services/stale_run_recovery.py
- backend/app/services/strategy_performance_ledger.py
- backend/app/services/tool_service.py
- backend/app/services/tool_types.py
- backend/tests/db/test_nexus_decision_genome_chain_pg.py
- backend/tests/db/test_objective_receipt_outcome_pg.py
- backend/tests/outcome_packs/test_outcome_pack_metrics.py
- backend/tests/services/test_nexus_objective_learning_spine.py
- backend/tests/services/test_objective_revision_contract.py
- backend/tests/services/test_play_outcome_reader_preflight.py

## This checkpoint

- Shared objective contracts preserve stated UTC calendar dates and keep them
  stable on unrelated revisions. Existing-contract replanning retains the
  agreed contract.
- Dated progress cannot be fulfilled by a rolling aggregate. Until dated
  source evidence and attribution are reconciled, the primary result is unknown
  (or not started); supporting rolling observations are explicitly labeled.
- Monetary aggregation and objective receipt credit reject malformed, missing
  or mixed currencies and nonfinite values; receipt validation and replay
  identities remain in place. Chat and Voice receive the same currency and
  dated-progress metadata from the shared read.
- Offline targeted regression: 318 passed (including the 13 new parameterized
  calendar/monetary cases), two warnings; no PostgreSQL, browser, signed-in
  provider, full regression or fresh model evaluation claimed.

## Remaining gates (do not mark these PASS)

| Mandatory checklist requirement | Status at this checkpoint |
| --- | --- |
| S1 Freshservice clean/restart and S2 original sales objective, same spine | Hosted same-tree proof not obtained |
| AUTO-1 to AUTO-5 | Same-tree unattended proof not obtained |
| AUTO-6 | OPEN: carry business-effective dates through registered recipe and receipt; compute dated source truth; record verdict and workspace-bound below-target replan exactly once |
| NEXUS-DG-001 stages 1–11 | OPEN: signed-in fifth separately approved and verified outcome must change saved plan ordering; replay adds no credit/revision |
| NEXUS-LEARN-001, code health | No qualifying same-tree evidence established here |
| Independent reviewer and owner | No sign-off; engineering author is not independent |

Next sequence: reconcile remaining candidate changes around Core receipt and
measurement authority, calendar-window measurement, approved research evidence,
scheduler and recovery; then pin code and harness and collect registered
same-build evidence. The earlier candidate's proof does not transfer to a
different tree. No hosted checks, live provider use, database migration,
deployment or paid evaluation was initiated for this checkpoint.
