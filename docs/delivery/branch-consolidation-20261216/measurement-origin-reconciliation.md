# Measurement scope reconciliation and same-tree qualification handoff

Predecessor remote commit 60f164e00d4d0a277bb39b1219ba29ea5e58f746; product tree 4a25dab6d1a45d486463f178f68d6436046f97c7. Development remains the reconciliation target. No customer data, production migrations, or paid providers.

## Historic source cross-reference

Branch fix/nexus-measurement-environment (1472eae80), including 622afebcd, 14c8a2b8c, ae6bbeee1, 3285b557f, 972eb41fe, 368e9db30, and c9c69e9bb: the previous implementation used direct tool invocation and Freshservice-specific definition bindings. The shared product's newer compiled read and versioned receipt source must remain canonical. Preserve the historical strict originating workspace ID, active connector status and no unscoped observation operands within that newer engine. Match existing sealed receipt source when the ACTIONED projection has no connector_id; reject contradictory bindings. No fallback connector or replaced environment. An observation-dependent recipe without compatible provenance stays pending and eventually inconclusive (not success or failure).

The old source remains intact; historical direct-invoke and Freshservice-only authority are not reactivated. Unit regressions cover missing/foreign/deleted/inactive connections, workspace replacement, valid receipt-derived source and observation deadline. Add six real disposable PostgreSQL scope cases using the canonical environment-binding trigger. PostgreSQL cases require the hosted disposable environment; local collection is not proof.

## Predecessor observed qualification

- [593 backend and 42 Front/Voice checks with TypeScript PASS](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49968502298), [359 migrations PASS](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49968584477).
- [Freshservice clean and restart/reinstall PASS](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49968584547).
- [CRM five-outcome signed-in result PASS](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49968584718): 21 named assertions; five distinct verified votes; equally eligible rival led at four, measured Play led at five; saved revision and same workspace; replay did not change credit or revision.
- [Primary loss](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49968584559) reached actual saved, changed, workspace-bound strategy after independently verified loss; replay passed. Overall FAIL because export required a stale created-record check for an existing-record update. Do not promote the prior failed job to PASS; repair reducer to require both original update seal and exact source checks, add terminal verdict and scoped shadow candidate checks.
- [Unattended approve/crash](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49968584514): both arms had exact single mutation, original receipt, independent measurement, no duplicate credit; crash actual sweep/reconciliation passed. Both job results were FAIL: observer compared legacy default-zero order_index instead of runtime-written step_index; also no persisted below-target replan, changed approach, terminal target verdict, or later plan reference in that carrier. Correct observer without waiving gates and export safe target diagnostics. Do not manufacture a target for an unspecified objective. A separate source-derived target confirmation/primary-loss scenario cannot substitute for the required single composite unattended run.

All predecessor results are diagnostic on a successor until same-tree requalification. Independent historical/model audit, complete code-health and owner acceptance remain open.
