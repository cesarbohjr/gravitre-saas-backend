# Shared decision clock and verified learning reconciliation — 2026-12-16

Development target: `5e3717f6ecc72c065794d2c7661ee7ab434f9d9f`. Product parent: `7ff0ab102ad53c8394aa7019b432276e19861679`, tree `9b46ad463873c52c7d19fa931d27816deb5bf0a1`. Existing isolated product checkpoint only. No external provider, paid model, production migration, deployment or branch retirement.

## Root cause and repair

The registered signed-in primary-loss fixture observes a real synthetic provider loss after the original action in the next target month. Its scheduler advances to the trusted measurement decision instant, but the strategy ledger used its independent real wall clock for both the upper bound and 30-day lookback. The append-only shadow candidate was present yet the exact successor was missing its ID. The local reproduction also froze the old ledger wall clock so the fix cannot pass by patching both clocks to the same value.

Thread one timezone-aware UTC, server-owned decision instant through the scheduled progress read, business metric window, strategy cohort query, dated shortfall validation and saved plan timestamp. Persist the qualified strategy observation's decisionAt. The public interfaces accept no clock override; ordinary decisions default to server time. Preserve upper/lower evidence bounds, complete pagination, workspace/tenant/metric provenance, per-receipt deduplication, the five-outcome ranking threshold, exact frozen contract, separate approvals and replay fences. One scoped shadow loss is referenced in the new saved strategy but is not a promoted learned preference; the existing source-of-record loss review can adjust the proposed order without establishing causal superiority or write authority.

New staged synthetic end-to-end regression creates a real ACTIONED/receipt and independent loss readback through product measurement and durable learning; then proves the same workspace/revision lineage, exact shadow ID, single loss, no promoted rank, safe alternate Play order, no future/foreign tenant/workspace/metric vote, replay no duplicate candidate/revision and terminal inconclusive business verdict for missed receipted contribution. The original six-action lifecycle still demonstrates the fifth-outcome threshold and completion. This is offline product proof, not hosted sign-in.

## Financial regression cross-reference

The wider predecessor suite had an outdated financial fixture (no dates/amount basis). Restore positive valid later-day evidence and negative same-day, missing currency, inconsistent delta/amount cases; retain all workspace/receipt and delivery retry negatives. In the shared receipt aggregation, distinguish historical/unattributable timing from an otherwise in-scope counted revenue decision with invalid money. Historical outcomes cannot poison a valid eligible subtotal; invalid in-scope money makes attribution unavailable, not an incomplete number masquerading as a total. No change to credit admission, replay, currency or time rules.

## Hosted predecessor evidence

Exact product `a55ac2c0460bebe87b9b4e3c9a47e3b37b6d854d`, tree `78d347e5c72abb617823fadd5079dcb5292224d3`:
- [623 backend and 42 Front/Voice PASS](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49970743545); [359 migrations PASS](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49970821358).
- [Freshservice clean and restart/reinstall PASS](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49970821267).
- [CRM five verified outcomes PASS](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49970821238), all 21 named checks, only fifth result changed saved order, same scope and replay.
- [Composite approve/crash both mechanics PASS, overall FAIL](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49970821272). One provider mutation and original complete receipt, matched independent record, source/connector, no duplicate credit/audit, actual forced kill, sweep and reconciliation. Both lack confirmed numeric target, saved adaptation and terminal verdict; pair reducer correctly refuses Gate 3. No fabricated target.
- [Primary loss FAIL candidate reference](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49970821366) despite verified loss and changed persisted strategy. Next targeted run must prove entire registered sequence on the successor with its original reducer. Do not combine these different pins as M1 acceptance.

## Local tests and open code health

Expanded 24-module local run: **437 PASS, 100 subtests PASS, one pre-existing FAIL**. The unchanged original Salesforce-only won-revenue objective test `tests/outcome_packs/test_outcome_pack_objectives.py::test_objective_sentence_becomes_verifiable_plan` expected a direct achievable plan, but the current HubSpot-bound direct Plays correctly refuse Salesforce-only dispatch. Reproduced on the product parent before changes. The source-specific requirements were introduced by `f07cc80ae` and `f819781cd` to prevent unfenced evidence-selected writes. Do not remove this test, label it passed, or relax provider/record/connector lineage. Follow up with a properly catalog-bound Salesforce-capable direct route and independently verified recipe before certifying broader connector/code health.

## Remaining

Register targeted signed-in primary-loss rerun, exact successor pin, no reducer relaxation. Finish separate in-run explicit research target confirmation, revision-fenced successor contract from the original sealed action, then the single unattended composite AUTO-1–6 with target/receipt/learning/verdict on one immutable build. Full code health, historical Nexus audit, independent reviewer and owner acceptance remain. M1 NOT CERTIFIED. No autonomy/financial expansion until certification.
