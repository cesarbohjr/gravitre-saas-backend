# Development-first consolidation — 2026-12-16

**HOLD / NOT CERTIFIED.** Integration candidate, not authorization to promote or delete branches.

## Immutable starting points

- Authoritative development: `5e3717f6ecc72c065794d2c7661ee7ab434f9d9f` (tree `9061b2e1b7c7860322c1a11aa477c47bd762071f`).
- M1 revenue-and-lifecycle candidate: `f819781cd330e88eaf03933fe27be3b8db70163e` (tree `a504bdf55e1807b3b1a8bef1b63e18a2632e29fc`), 122 commits beyond their common development ancestor.
- Clean local three-way merge: tree `c9826ce2fe24d863b39a5446ecad8bbe5abe5cc1`. Four financial-preservation blobs are identical on both lineages; the development AGENTS.md continuity policy is retained. Initial product merge changes 255 paths: 99 additions, 156 modifications, zero file deletions.
- Master Plan from `e2e6c84fdf762afc8cabf809428452259be0c589`; latest amended checklist, D01–D12 gap ledger and S2 specification from `9f7a131bd59bab422c4872bd1dba73972775c613`. These preserve the actual approval-before-research and exact in-run sealed write requirements, not the earlier superseded approval sequence.

## Complete reference census (snapshot, not cleanup authorization)

`inventory.tsv` records all 630 references and immutable tip SHAs. The comparison is against the clean initial merge, before the supplemental repairs and evidence recovery in this checkpoint. For ancestry-contained branches, history is reachable; for net-content-identical branches, every changed final blob or deletion matches that baseline, though history can still differ. Neither automatically authorizes branch removal (intermediate commits, PR references, external run artifacts, and later changes are separate considerations).

| Classification | References |
| --- | ---: |
| Ancestry contained, including development | 181 |
| Divergent ancestry, exact net content match | 39 |
| Semantic review required | 410 |
| Total | 630 |

The semantic-review set contains 407 distinct tips, reduced to 344 maximal independent tips (`maximal-review-tips.tsv`). Of those, 175 date to October, 131 to December, 16 to November, 15 to September, 7 to July and 2 to August 2026. Review descendants before ancestors, but do not infer supersession solely by timestamp or name. Maintain all source refs while this work is incomplete.

## M1 lineage and evidence

21 of 30 M1-named references are ancestors of the combined baseline. Two focused QA branches are workflow-only relative to their merge base: `checkpoint/m1-two-lineage-focused-qa-20261216` and `checkpoint/m1-unified-focused-qa-20261216`. Their exact workflow blobs are archived here, not installed as active workflow definitions.

Six registered-carrier branches have precisely the same historical product trees (backend app `d45619a0344c2bd41a1b7a7771f1e4eb57802345`, web `b2048b8a866eb44622f6bf7ec652527b047840cb`, migrations `c71f1adf4c323b836147e29c97e7ebed90842187`): registered-pins, s2-carrier-preflight, s2-full-schema, s2-reconciled, unified-security-QA and registered-evidence. Compared with the new candidate, their shared old product tree would remove 134 files and change 216; no product files are absent from the newer candidate. Do not merge their old trees wholesale. Their substantive differences still require semantic review, specifically security, connector neutrality and regression behavior.

The latest registered carrier `2472e75a5bf96f92c5b015080cbc1825488f4b0e` supplied exact historical evidence/status files, workflow snapshots and harness scripts; separately archived earlier-carrier differences preserve variant harnesses and pins. Archives are deliberately inert; .py and .sh files carry .txt suffixes. No old pin is claimed to qualify the new source. Remaining historical `experiment/m1-canonical-rehearsal-20261203` is still pending detailed product and test review. Source branches remain the authoritative reference for anything not copied here, including external Actions artifacts.

## Reconciled engineering

- Core: restore the existing update receipt query's independence from optional create-provenance columns. A new CRM continuation uses the existing separately read, generation-bound verified create source; it refuses missing/mismatched record, generation, connector or environment. Existing `test_a9_v2_measurement_source` covers missing columns. The continuation tests now use typed provider IDs and source fields, and add generation, absent-provenance and environment negatives, not a weaker gate. Preserve Core's unconfirmed-finalization regression test from `660f74ebf900cc3a459062ce215281b72095f594`.
- Nexus: preserve compiled preflight, current source-account proof, receipt lineage and monetary checks; independently refuse substituted or missing connector IDs for both ordinary current and baseline reads when a connector is bound. Port this narrowly from `1472eae80062060ce66c108f391292d0300b3661`. The older environment/observation-scope cases still need contract-level porting and qualification; do not claim this entire branch reconciled.
- Front and Voice: retained candidate's shared read/progress and consent controls. No separate planner, provider path or authority; remaining divergent Voice and Front branches are in the census and require review.
- Integration: restored the controlling requirements and archived historical qualification workflows without creating automatic trigger paths. Retarget the registered runner to the published candidate commit and tree; run full regression, disposable migrations, registered S1 and S2 and all AUTO criteria, historical evaluation and reviewer sign-off before promotion.

## Offline test checkpoint

7 focused pytest modules: payment reconciliation, unconfirmed finalization, compiled outcome reader preflight, A9 v2 source identity, receipt-bound CRM readback, dated receipt pace and consolidated objective lifecycle. **120 passed, 26 subtests passed; 1 dependency deprecation warning.** Python 3.12, local test venv; pytest-socket disabled internet sockets while permitting Unix sockets for asyncio's internal self-pipe. The first overly restrictive socket run had 119 passes and 1 failure because the asyncio event loop could not open its internal Unix sockets; no test assertions or thresholds were weakened. Corrected sandbox invocation passed the same application suite. Initial 222 changed Python files parsed. This is not the full locked environment/CI, live provider evidence, database qualification or independent certification. Existing whitespace issues on the earlier candidate remain review items.

No production, main or development update, managed DB migration, paid evaluation or branch deletion is authorized by this checkpoint. Preserve historical results by reference, but never mark them as fresh same-tree evidence. Next: exact-build registered qualification; complete the rest of the semantic crosswalk and promote only verified improvements to development.

## Successor: D12 privacy guard and cross-organization ML ownership

The first published combined candidate is `3c1ce02e9bcb9338a2dc9a89160ac11fc3620951`, tree `ca212f5c8181b4cdec17c1b030eb3ee793840183` (GitHub matched the local tested tree). Hosted focused run [49967625196](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49967625196) and complete 359-migration run [49967718202](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49967718202) were initiated for that exact predecessor. They do not qualify the successor by themselves.

The subsequent semantic cross-reference found two actual missing product fixes on the Nexus lineage, not merely historical branches:

- `d6cf125af5a0ddc525f73cfa2d141ac33f1d3469` (D12): port the existing no-durable-copy-by-default guard and admin controls for legacy Notion, Confluence, HubSpot, Zendesk and Workday ingestions, including both worker paths. The only three-way conflict was the already recovered, newer gap-ledger document, retained verbatim. Add the authoritative `DATA_RETENTION_AND_STORAGE_CONTRACT.md` from `51423f8b8646e8841013ef5884e8a6e86966a9bf`. The older implementation accepted approvals without expiry and treated a missing source row as unclassified; the actual approved contract requires time-bounded approvals. Require explicit future expiry, typed purpose/approver and the connector's actual environment; refuse unavailable, untyped or ambiguous job-source lookup. Explicit upload remains outside this legacy-sync path; full source/backup/provider data inventory, deletion and user-directed destination acceptance remain open. No existing data was purged and no connector permission was changed.
- `20d9dda1812a429a4297b2e43fda01a54f60479a`: recover the tenant-owned `training_jobs` check before scheduling a training worker, including missing- or foreign-organization denial tests. No training jobs started or paid model evaluation performed.
- An expanded regression exposed a stale exact workflow sequence assertion: the current meeting Play has a deliberate receipt-bound post-create readback. The test now retains every preapproval and exact write binding assertion, additionally asserts the mandatory final read-only receipt reference, and validates the whole graph. No extra write or threshold waiver.

**Successor local regression:** 38 targeted test modules, 523 passed, 106 subtests passed, one dependency deprecation warning, no failed or skipped tests, network sockets blocked (Unix sockets permitted for event loops). This includes the original scoped receipt/financial/learning tests plus research, workflow, privacy, quota, ingestion, provider-deletion, tenant training ownership and HTTP interlock controls. The initial broad check found one stale graph assertion and two fixture-environment import errors from missing SAML dependencies; the successor suite corrected the graph expectation, installed the required dependency and reran the original controls. The 359 migration files/tree are unchanged from the first published candidate. No final same-build acceptance is claimed.

Further Nexus source work is still outstanding. D06 saved asset discovery on the older fork falls back to an unscoped base definition and describes selected assets as reused even without an execution binding; do not add that as an executable authority until workspace scope and actual dispatch are reconciled. D03/D04 old research-lead/calculation code and DG/LEARN audit/ablation records are preserved at `9f7a131bd` and need adaptation to the newer shared research, currency and policy contracts (historical results are not new model evidence). Inventory-only branches: 49 of the original 410 semantic-review references had no divergent product, Voice or Front path; 361 had at least one. All 630 original source refs remain intact; this is not finished cleanup.

## Live revalidation — 2026-12-16 Pacific

Remote HEADs at inspection: development `5e3717f6ecc72c065794d2c7661ee7ab434f9d9f`, candidate `6dfc74ebf4f592402c18076c7642d12637dab256`, registered evidence `6a2212e024ef85d0cfc02a24ecc5c4fd1d3d4c42`. All 630 non-symbolic remote refs were cloned and independently enumerated against each base. For each divergent ref the merge-base-to-tip touched paths were compared against the exact base-to-tip differing paths (rename detection disabled). These files supplement, not replace, the original inventory; ancestry and matching final blobs are NOT semantic verification.

| Base | Ancestry-contained | Exact net content | Semantic review |
|---|---:|---:|---:|
| Development | 160 | 43 | 427 |
| Consolidated candidate | 181 | 39 | 410 |

[Migration replay](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49979803301) and [focused backend/DB + Front](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49979803357) passed on the pinned candidate. [Signed-in composite](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49980453303) did not pass: approve artifact 17082684885 reports the exact write, independent measurement and all target-gate negatives passed, but the confirmed target was not persisted; downstream adaptation not demonstrated. The reducer checked the wrong field for preapproval reads; the fixture records strict integer counts as research.reads_before_request and research.writes_before_request. Correct the evidence reader without weakening either invariant. Add fixed-label settlement wait diagnostics to distinguish source admission, original gate, and atomic CAS refusal; no business logic or permissions changed by diagnostics. Full historical audit, signed-in S1/S2 and independent review remain mandatory. No commits on development, no production operations, no paid evaluation, no branches deleted.
