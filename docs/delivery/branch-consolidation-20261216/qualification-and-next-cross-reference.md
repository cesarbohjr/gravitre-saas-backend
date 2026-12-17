# Consolidation qualification and next cross-reference

Product candidate: 60f164e00d4d0a277bb39b1219ba29ea5e58f746
Tree: 4a25dab6d1a45d486463f178f68d6436046f97c7
Development remains 5e3717f6ecc72c065794d2c7661ee7ab434f9d9f.

## Exact candidate hosted results

- 49968502298: backend report: 593 cases, zero nonpassing, 42 modules, exit 0; Front/Voice 42/42, zero failed or pending and typecheck exit 0.
- 49968584477: PostgreSQL major 17 source=359 installed=359 missing=0 extra=0 source_duplicates=0 ledger_duplicates=0.
- 49968584547 (Freshservice clean/restart), 49968584718 (CRM replan), 49968584514 (unattended approval/crash) and 49968584559 (primary loss) remain in progress at the observed checkpoint.

These are intermediate results, not final M1 or general release certification. No live migration, customer writes, deployment or branch deletion.

## Recent branch comparison

- 1c8302913 (PR611 integration source guard): candidate preflight has newer, stricter exact source probes for scoped Play dispatch, shared Voice origin and fail-closed interrupted graph resume. Do not transplant the older source strings. Preserve historical evidence and confirm runtime behavior through the registered journey.
- 660f74ebf (Core write-finalization): logger and unconfirmed result handling present in candidate's canonical finalizer. Named regression test included in 593-case hosted PASS. Older surrounding implementation drops newer idempotent write and bounded census protections; do not wholesale merge.
- 1472eae80 (Nexus measurement): candidate's sealed source readback checks exact record, connector, environment and account on governed reads; current and baseline connector substitution refusal is now present. Historical branch additionally exercises default-reader eligibility and no-connector/observation cases: reconcile these legacy and observation-path constraints with the current shared engine, and preserve the five disposable PostgreSQL cases before closure. Do not overwrite current compiled read path with the older direct invoke path.
- 8c719aa8e (employee sentiment): privacy restriction present in current shared engine; 17 local offline tests PASS. No model call or employee sentiment processing.

The 410 remaining semantic-review references are a queue, not a statement that each represents unique unshipped engineering. Review maximal independent tips first, then inherited ancestors, preserving source Git refs and historical evidence until complete disposition and acceptance.

## 2026-12-16 Pacific — settlement serialization and QA archive reconciliation

Development remains `5e3717f6ecc72c065794d2c7661ee7ab434f9d9f`. Published existing checkpoint product `eb22214241164f5f2d4dc9095723d23cda55b4ff` tree `a6f9477846bacb28434ce85b87797fbf3b9a2ffd`, exact migration tree `095a6ae67b30a39d97862662160bf2c7dfde6607`. Same-pin backend/DB and Front [49987857272](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49987857272) and signed-in approve/crash [49987923866](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49987923866) (carrier commit `59c02b2f94a3ac428f04132bd916c752fada007c`) in progress at inspection. This documentation-only follow-up does not modify that carrier's executable workflow or repin product.

Both exact predecessor `19c9772f831765489dfbf54c2302c0f807905d3f`, tree `7c1dd61ed47e68a4ca76d57b4d27f0b5f75ebd1c`, [49985328670](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49985328670) arms completed with mechanics, independent receipt measurement and zero preapproval reads/writes. Both failed the same adaptive settlement guard, `sql_competing_run`; the crash artifact also proves actual forced-kill, original receipt reconciliation, no duplicate audit/credit and same-record sweep. Preserve the original sanitized reducer artifacts as [approve](settlement-19c9772/approve.json) (17084168897) and [crash](settlement-19c9772/crash.json) (17086155232). No current candidate certification from that predecessor evidence.

Cross-check divergent QA tips: `checkpoint/m1-two-lineage-focused-qa-20261216` tip `1366cbf44f5cb0faf5308494f31cd728627fcd6b` adds one workflow, archived byte-identically on the checkpoint. `checkpoint/m1-unified-focused-qa-20261216` tip `ebaee44aa7ce23ef166c970d61d8cb0de8961cee` adds nine workflows; eight exact archival copies. The ninth, `m1-revenue-census-focused.yml`, was archived at an earlier pin lacking 26 historical module selectors and their no-skip coverage checks. Preserve the exact later source file, inactive outside .github/workflows, [here](historical-qa-ebaee44aa/m1-revenue-census-focused.yml) (SHA-256 `97071aa720b13df29d6da1f80ea129f1b9f6bb7b7f7aced458d4add56a15d72b`), including strict expected module checks; original Git histories retained. It targets a55ac2c, not the current product; do not run it unchanged or infer new certification.

All 26 additional test files were present on product eb2221424; offline socket-disabled run against those exact files returned 406 passed, 6 skipped (all disposable measurement_origin_scope_pg cases missing local PostgreSQL), one dependency deprecation warning. The 382-test focused run had one further PG skip, 41 subtests. The expanded historical QA selectors, including knowledge sync privacy, tenant data deletion, ingestion lifecycle, ML training ownership, A9 measurement, finalization, receipt readback and DB scope, must be transferred into one current pinned qualification procedure; six DB cases must be run on hosted disposable PostgreSQL. Archival custody improved, not semantic closure of the two refs. This archive and the evidence ledger must be carried to development at final integration; no duplicate active workflows.

No branch deleted, new branch, paid model calls, customer writes, production migrations or deployment. M1 HOLD; full registered AUTO-1–6, historical audit and independent review require matching composite and other signed-in pin evidence; remaining 410 structural semantic-review entries are not reduced on the strength of archival matches.

### Hosted readback on the serialized product

[49987857272](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49987857272) finished SUCCESS for both backend/DB and Front on product eb22214241164f5f2d4dc9095723d23cda55b4ff. Downloaded artifact 17086375616 explicitly records that commit and tree a6f9477846bacb28434ce85b87797fbf3b9a2ffd. JUnit: 410 individual test-case elements, 503 declared including subtests, 0 failure/error/skips. Contains exact new `test_settlement_requires_verified_run_and_exact_gate_then_appends_once`, `test_same_tenant_two_environments_and_reused_name_never_share_state` and both `test_unsettled_target_*` route regressions. This qualifies the scoped database and routing controls, not composite M1. [49987923866](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49987923866) both signed-in arms remain running at readback.

The extra historical two-lineage QA selection on the exact product pin ran offline: 1,252 passed; one failed because the local Python environment lacks Pipecat (known PCM serializer roundtrip). Three additional Pipecat Voice test modules were unable to collect for the same dependency reason; no Voice PASS inferred, preserve them for hosted dependency-complete offline qualification. No acceptance assertion removed or marked passing. These counts overlap earlier selections, not an additive unique total.
