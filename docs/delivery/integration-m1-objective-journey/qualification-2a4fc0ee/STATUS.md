# M1 same-build evidence reconciliation — 2026-12-16

**Verdict: HOLD — independent M1 acceptance not established.**

- Product candidate: `2a4fc0ee642babbe382dcc322e98b6739a40c777`
- Product tree: `593e8d5f5535878ca7022416bd1f64c5722f5d4e`
- Disposable migration subtree: `a524033704473623881706420aa8aa1723627485`
- Product branch and registered S1 pin unchanged in this reconciliation. These records are evidence-carrier-only. No production/model spend/managed migration.

## Exact-build observed evidence

These are reduced, downloaded artifacts preserved as JSON, not source changes or external/customer evidence.

| Lane | Verdict | Run | Artifact |
|---|---|---|---|
| Focused backend / Voice / PostgreSQL | PASS 177/177, no failures/skips | [49947431417](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49947431417) | [17068720297](artifact-17068720297.json) |
| Focused Front / real loopback socket / typecheck | PASS 42/42, typecheck exit 0 | [49947431417](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49947431417) | [17068535323](artifact-17068535323.json) |
| Signed-in original sentence, full-census explicit USD, source-confirmation and governed continuation | PASS 24/24, both controls match Core, all 10 independent won reads repeated at confirmation, one canonical pending approval, replay stable, zero provider writes or cross-tenant/egress | [49947907204](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49947907204) | [17069645091](artifact-17069645091.json) |
| Missing currency refusal | PASS 12/12, unknown target refused continuation, zero writes/cross-tenant/egress | [49947907204](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49947907204) | [17069370106](artifact-17069370106.json) |
| Signed-in separate count objective, fifth-outcome causal learning | PASS 21/21, 5 independent outcomes, rank change only at fifth, exact scope, same-revision replay, no extra credit | [49947634545](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49947634545) | [17068880910](artifact-17068880910.json) |
| Explicit dated count target, approved outcome, below-target replan and terminal verdict | PARTIAL; mechanics, scope, persisted shortfall, replay, verified candidate and terminal verdict all true; `approach_changed=false`, `adaptive_observed=false`. No forced kill in approve arm. | [49948170447](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49948170447) | [17068233099](artifact-17068233099.json) |

Artifact identity checked for all six JSON files; the rank and both census arms explicitly report `m1_certified=false`. The full-census consent diagnostic stops before write approval; the ranking diagnostic exercises **opportunity counts**, not positive won-revenue. The count shortfall record has one successful receipt; do not assert a better alternative or alter under-sampled ranking simply to force a different order. The prior verified-failure deferral logic from 01b9fa9f is not present in the current replan implementation. Determine a safe, evidence-backed strategy adjustment with an eligible alternative and verify via actual saved-plan evidence; a revision or shadow candidate alone is insufficient to close the approach-change gate.

## Reconciliation still in progress

- Registered security/MSP isolated workspace tests: PASS 12/12, no failures/skips, zero denied egress; [49949584898](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49949584898), [17068572509](security-msp-17068572509.json).
- Native PostgreSQL 16.16 + Redis 7.0.15 recovery: PASS 5/5, no skipped/nonpassing, isolated network; [49949587520](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49949587520), [17067159909](artifact-17067159909.json).
- Real PostgreSQL Decision Genome: PASS 10/10, no failed/errors/skipped/uncovered; [49949587656](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49949587656), [17068933158](artifact-17068933158.json).

All three lanes are pinned to the same product; security is now qualified on this prior exact pin only. Native recovery and Decision Genome artifacts independently downloaded and pin checked.

## Independent review disposition

Required gates not closed: original S2 positive provider-verified won revenue through consent, separate approval, receipt and independent readback; actual composite AUTO-1–6 including recovery, genuine adjusted approach, safety; S1 Freshservice clean/restart (formal registered S1 repin requires independent Nexus review); full code-health and live signed-in Front/Voice runtime; NEXUS-LEARN-001 117 historical matched model evaluations under the existing no-spend restriction. Independent reviewer and owner sign-off outstanding. Do not advance protected branches or run final twelve Master QA workflows before genuine acceptance.

No prior-build verdict is transferred to this candidate. Request independent Nexus/Integration review of these exact artifacts and remaining blockers, without waiver.
