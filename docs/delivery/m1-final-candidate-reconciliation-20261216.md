# M1 final candidate reconciliation — 2026-12-16

Status: **NOT CERTIFIED — qualification candidate registered; blocking gates remain.**

## Single product identity
- Commit: `bf814825c136be85072b31c2d99e414f64db644f`
- Tree: `c7d0dcc87418045aa260685ce27f4543ce51bb5f`
- Parent: `b44befe8905b886ad12944396e0ab8c693244eaf`
- Delta: Nexus strategy key attribution and its regression test only. [Targeted candidate run](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49882863080): 63 passed.
- All registered acceptance and regression workflows must check the exact candidate commit/tree. Earlier successful results remain historical references, not same-build certification.

## Independent review matrix (engineering evidence, not reviewer sign-off)
| Gate | Evidence at registration | Disposition |
| --- | --- | --- |
| 1, signed-in Freshservice and CRM | Previous product [S1](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49879430161), [S2](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49879430173) passed. | Requalify on exact candidate and review shared spine. |
| 2, AUTO-1–6 | Earlier evidence only; do not infer exact-head pass. | Pending same-build evidence. |
| 3, unattended adaptive journey | [Previous product control/crash comparison](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49881925705) failed. Control demonstrated approved provider effect, exact seal, tenant isolation, independent measurement and replay stability; did not demonstrate all post-write steps, persisted below-target replan, changed approach, terminal verdict against target or later saved plan use of learning. Both arms failed overall. | BLOCKED; repair/qualify real journey without manually changing its goal or supplying a plan. |
| 4, Nexus and code health | 117 historical capability records structurally consistent; 4 archived blobs verified; 48 records have changed declared sources. Historical audit remains blocked, not a fresh matched quality result. Historical v2 predictive regression remains. Prior [backend regression](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49879429861) has incomplete/skip evidence; completed shards did not pass coverage. | BLOCKED; exact-build coverage with no unapproved skips, fresh matched Nexus evidence and remaining health gates. |
| Independent review and owner acceptance | None inferred from engineering artifacts. | PENDING. |

## Qualification changes
Retarget existing registered workflows and comparators only; no protected branch or production mutation. Supply existing voice and PostgreSQL extension dependencies and cache static tokenizer assets before network isolation. Fail any full backend shard or combined inventory with skips. Historical provenance and actual matched capability closure remain separate checks. No paid model calls or live provider writes; use isolated synthetic fixtures. No further autonomy expansion until the checklist's gates and independent review are closed.

Use the authoritative M1 acceptance checklist as the governing scope. A failing run remains a failure; isolated fixture success cannot substitute for the full journey.
