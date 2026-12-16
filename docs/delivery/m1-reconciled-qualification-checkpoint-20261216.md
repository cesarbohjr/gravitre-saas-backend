# M1 reconciled candidate qualification checkpoint — 2026-12-16

Product: `84cf95cf2627e9a20445de7d711b01fbd247c5b2`, tree `a797a1a2b1f75a9a4ded18e28c63ae7abd3e076a`.
Migration subtree: `f30415a27aabe975b55d6dfaf4029280b4283d3b`; 357 active migrations, six legacy SQL archive files (not replayed).
The product ref is unchanged. This checkpoint is harness-only, NOT an M1 certification.

## Run evidence
- 49831392501: 79 passed, 1 failed and 1 skipped; missing PostgREST binary. No other observed failures. Corrected harness pins v16.6 by checksum and allows only loopback in isolated network namespace.
- 49832356935: PASS: corrected focused run reports 81 passed, zero failures or skips, one warning, exact commit/tree verified and no issues in structured result. PostgREST 16.6 confirmed. This is not M1 certification.
- 49832580554: failed before replay because recursive inventory also counted six archived SQL files.
- 49832831775: workflow syntax failure during inventory correction; no jobs run.
- 49832892869: PASS: PostgreSQL 17, all 357 active migrations applied, missing=0, extra=0, source_duplicates=0, ledger_duplicates=0, bootstrap verified with exact product and tree. Real registered source identity gate uses exact product and tree. Disposable DB only.

## S2
The staged S2 workflow and preflight are pinned to the same product and tree, same registered fixture and full migration subtree. No simulated development ref. Bash syntax checked locally. Focused and migration gates both passed. S2 harness committed atomically on the registered evidence branch as f0fd0831e6bbd0d20f512100f823d964ffc9ba2c; run 49838719195 is in progress. S2 still must prove the four-to-five verified outcome ranking shift in a single workspace and replay stability.

## Open code-health reconciliation
A static audit identified legacy tests carried in the reconciliation that target the old pace contract:
- `backend/tests/services/test_objective_verified_pace.py` calls the old five-argument function; the canonical function requires explicit workspace and source rows and rejects advisory or unconfirmed targets as achieved evidence. It must not be reintroduced through compatibility shims that bypass the canonical receipt join. Rebase equivalent assertions on the current receipt-backed fixture, and retain negative controls for advice, approval, scope, readback timing and currency.
- `backend/tests/db/test_nexus_decision_genome_chain_pg.py` fresh_shortfall still uses a legacy target shape without platform definition confirmation or dated kind, expects `measuredVsTarget` and `behind_target`. Current contract uses a confirmed dated target, `verifiedProgress.datedOutcome`, `below_target`, and receipt-backed, business-effective-date evidence. Update the actual PostgreSQL scenario to construct a valid confirmed target, approved receipt/source and current revision linkage, then assert a single same-workspace successor, action-order improvement and unchanged credit/revision on replay. Do not simply change field names or bypass the join.
- Current `test_m1_dated_receipt_pace.py` exercises canonical receipt-backed date and scheduler mechanics, included in the focused run. It is not a replacement for the full signed-in and PostgreSQL acceptance proofs.

A test-only successor acf0617ddae1a0734b8cb4bb9c8820685ae3ba6f (tree 987b4aa7a21aba6e3f2329acff60dd2500315294) reconciles the old unit tests with the real receipt/approval/lineage fixture and the PostgreSQL shortfall test with the actual rolling SLA metric. The registered Freshservice SLA recipe has no business-effective date, so the test must not fabricate one. Dated CRM evidence remains independently exercised through the canonical registered recipe. The test-only successor changes exactly two test files; no runtime files or migrations changed. Isolated regression run 49839185898 is in progress. Keep code-health open until the verdict; retain original product pin for the active signed-in S2 run. If product/test files change, pin the new product commit/tree and renew same-build evidence rather than combining evidence from different candidates.

## Certification hold
Core, Nexus, Voice, Front, integrated Freshservice and CRM original journeys, AUTO-1–6 and mandatory historical evaluation/independent evidence review remain gated; no paid model evaluations authorized. No production migrations, deploys, feature enablement, or new autonomy expansion.

## Successor correction and exact-build qualification (2026-12-16)
The old S2 run 49838719195 failed after slot 1 write verification, at measurement_returned (RuntimeError). All 357 migrations applied; no denied egress. Ranking never ran. The artifact did not record individual measurement predicates, so its precise failure is not established by this run alone.

Regression 49839185898: 84 passed / 2 failed / 0 skipped, including a passing fresh shortfall scenario. Both failing cases exposed the shared recommendation verification bridge rejecting its own valid receipt because canonical play_key was missing before the provenance check. Fixed by attaching the already validated Play identity to verified_metadata and canonical org_id to the proof envelope before calling the unchanged receipt predicate. Added five lineage cases (13 total) including wrong-play refusal and canonical identity overriding caller metadata. Product checkpoint: `90c36a1df24a4a6b94956afe40bebd56655deba1`, tree `d1bc739bf1ae9ddc2b4764dbceb451f1dd1cc1e1`, migration subtree unchanged. Regression run 49840328515 passed all 99 cases, zero failures or skips, one warning. Real signed-in historical ranking is still unproved. No compatibility bypass.

Harness commit `2ed06265a29432167118ea511b905ce1d19576f7` repins registered S1 clean/restart, S2, migration inventory, carrier gates, Core/Front, Voice and integration smoke to precisely the corrected product. S1 uses all 357 active migrations and the genuine registered ref. S2 emits allowlisted booleans for unchanged slot proof predicates, not credentials or arbitrary provider payloads. Core and Voice allow loopback only inside the disconnected network namespace. No acceptance criteria were removed. Runs at dispatch:
- M1 reconciled carrier and recovery focused qualification: 49841218820, in_progress
- M1 Voice platform readback isolation: 49841219201, in_progress
- M1 shared candidate integration smoke: 49841219105, in_progress
- M1 isolated signed-in qualification: 49841219122, in_progress
- M1 isolated CRM recommendation and saved replan: 49841219144, in_progress
- M1 reconciled candidate disposable migration replay: 49841218893, in_progress
- M1 Core shortfall and Front contract qualification: 49841219173, in_progress

Harness commit `ce3765d6cd692cabf67483f71857b364d41ebeaa` repins sharded full backend, web code-health, frozen offline ranking and empty-scope negative control. Do not confuse deterministic frozen ranking contribution with fresh matched model evaluation; no paid provider/model authorization. All active evidence must bind to the same product/tree. Certification remains HOLD, no production or main/development change authorized.

Additional runs observed on the code-health harness commit:
- M1 complete backend regression on the shared candidate: 49841347503, in_progress
- M1 preregistered Nexus Play ranking ablation: 49841347487, in_progress
- M1 shared candidate web regression and build: 49841347339, in_progress
- M1 Nexus empty scoped selector boundary: 49841347406, pending
Front contract job (49841219173) passed 61 tests in 3 files. Registered S1 preflight (49841219122) passed; clean and restart/reinstall journeys are running. These are partial gates, not M1 acceptance.

## Qualification results on 90c36a1 and next repair batch
- 49841218893: PASS PostgreSQL 17, source=installed=357, missing=extra=source_duplicates=ledger_duplicates=0.
- 49841218820: PASS 81 focused checks, zero failures or skips.
- 49841219173: PASS Core 15 with verified_rank and fresh_shortfall; Front 61 tests passed.
- 49841219105: integration smoke PASS.
- 49841219122: signed-in clean PASS, all 13 registered assertions true; restart_reinstall failed at 8b receipt not completed/committed, exactly one effect and receipt passed 8a. No denied egress. Sanitized artifact did not expose receipt status or commitment boolean, so no specific recovery root cause inferred.
- 49841219144: five independently verified distinct outcomes, same original recommendations, no duplicate credit, all six measurement predicates true for each of five slots, fifth outcome changed saved ranking within stable scope/bindings, replay unchanged. Overall FAIL: exact coexistence readback false despite runtime_decided_samples=5. All other assertions true. Artifact 17021810706. Do not waive the full ledger readback condition.
- 49841347487: frozen 200-case ranking comparison passed (60% influenced; top1 accuracy 0.65 vs 0.375 strategy-ablation; no-value zero-change control). Historical coverage failed for 14 missing evidence path references. All 117 audited entries BLOCKED; actual historical files exist in frozen evidence fixture 9f7a131bd59bab422c4872bd1dba73972775c613, not in candidate. This is distinct from fresh matched evaluation, for which paid provider calls are not authorized.
- 49841347406: PASS empty scoped selector negative control.
- 49841219201: Voice 626 passed, two failures due to old tests expecting an unbound run's verified row to remain visible; current workspace authorization correctly refuses it. Retain that refusal, separately validate in-workspace mismatched receipt.
- 49841347339: web 3086 passed, 3 failed, 5 skipped; same lifecycle test file, explicit accepted/approval states flattened into generic checking label. Build step completed. 
- 49841347503: four of eight backend shards failed while four still running at inspection. Completed shard reports list 65 failures total (11+33+14+7), many in governed writes and recovery. Do not classify as harness-only without diagnostics. Full code health remains open.

Candidate successor `d3cfccae925663960a3848cf8529057cd893cc8f` tree `06d616dcc3586017fc2784b77f98cf566d5308c1` changes four files only relative to 90c36a1: Front lifecycle rendering retains explicit accepted/approval labels without masking uncertainty or contradicted verification; adds two controls. Core/Voice tests distinguish unbound row exclusion from authorized row with mismatched receipt, retaining both negative controls. No backend runtime, migrations or learning behavior changed. Python compilation and git diff --check passed; hosted verification pending.

Registered harness `d72040a03e4b2d8860b0f281bb3a3d7372d93886`: same-build Front full code health (49845343144), Voice (49845343157), S1 (49845343148) and S2 (49845343379) running. S2 emits only allowlisted exact-coexistence failure reason; S1 emits allowlisted receipt status and dispatch commitment flag. No gate change. Recovery diagnostics harness `a0ceeeb4e93ee75eeff40fbef768c1ec038ad17f`: 49845460578 runs six implicated test files in isolated network with pinned PostgREST and synthetic settings. These jobs are not certification; other same-build lanes must be renewed after remaining product fixes. Hold all further autonomy expansion and production changes. 

### Staged recovery harness correction (not promoted or run)
Code review confirmed ordinary queued redelivery refuses an in-flight graph checkpoint; the separately fenced stale-run recovery service is the designated owner. The existing restart driver invokes ordinary worker redelivery only, and the thin test app does not start the stale scheduler. The isolated harness successor `39bfc2502c8c87bb0ec49e0e441ccd9080dd2e37` tree `6a32b535bd0e683adfb1ac8a709778fea33d9b65` (checkpoint/m1-restart-fenced-service-harness-20261216) adds the same recovery service used by the scheduler as a child operation, checks the disposable loopback endpoint and an exact single-run dry-run scope, waits real elapsed minimum permitted 5-minute staleness without rewriting timestamps, then requires continuation and redelivers twice to exercise replay safety. Original signed-in acceptance rubric unchanged. Both fixture modules compile and diff check passes. This is staged, not yet qualified or selected as the common product pin. Await current recovery diagnostics and remaining product fixes before promoting; do not claim the service settles the receipt without hosted proof.

## Successor recovery qualification (2026-12-16)
On d3cfccae: Voice run 49845343157 passed 628 tests without failures or skips; full Front run 49845343144 passed tests, lint, typecheck and build; S1 clean job 153589965801 passed. Original restart and S2 were still running at inspection. Focused recovery diagnostics 49845460578 found 7 passed and 20 failed. Specific fixture mismatches: missing durable recovery key and bound source on synthetic readback; SQL adapter lacking NULL predicate and connector rows; omitted P27 subprocess asset; Objective fixtures using retired planned status; graph scope fixture lacking journal acknowledgment. Restored historical P27 asset unchanged; its no-receipt scenario still needs actual qualification, and may require a separate fail-closed and receipt-backed process test rather than changing product guard semantics.
Checkpoint d0670f0e88851de2268e4cecab421c3c07095b1f tree 20e97f73cb14ea92d01e229ee2b1d85b961308dd extends the fenced recovery driver with eight test-only corrections including the new refused-journal negative control and real PostgreSQL connector scope rows. No additional runtime files or migrations changed. Static Python compilation and diff checks passed; running targeted suite (including throttle) and original registered S1 pair on the exact successor. Earlier candidate evidence remains historical, not same-build certification. Pending S2 reason and full backend issues must be resolved before consolidated independent review. M1 HOLD; no paid model calls, production changes or expansion.
