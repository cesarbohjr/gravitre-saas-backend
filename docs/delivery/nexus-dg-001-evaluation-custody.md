# NEXUS-DG-001 evaluation evidence: custody and preregistration

**Owner (custodian of the process): Nexus**, named by the project owner on #638.
**Status:** preregistration draft. No data is held, collected or approved by this document.

This covers the evidence the Decision Genome gate needs before any learning,
accuracy or lift claim: an approved cohort, independently held labels, and
same-run verified outcomes. Synthetic fixtures qualify mechanics only; they are
never evidence of lift.

## 1. Separation of duties

| Role | Holder | Holds |
|---|---|---|
| Custodian | Nexus | This preregistration, the cohort manifest (ids and hashes only), the evaluation harness, the evidence manifest |
| Label holder | **Platform Integration** (designated by the project owner; builds no model) | The sealed holdout labels and their hash commitment |
| Consent authority | Each customer org's admin, via the existing `training_consent` disclosure | Per-org, per-model consent with `scope_digest` and policy version |
| Promotion | User governance: the org's consent under `training_consent` | No separate promotion approval (owner decision, see §6) |

Nexus never sees holdout labels before a run's predictions are frozen and
hashed. The label holder never edits predictions.

## 2. Cohort admission (all must hold, per org)

1. Current `approved` consent for the specific model under `training_consent`
   (same `scope_digest` as the disclosure in force). Revocation removes the org
   from future runs and from any held dataset.
2. Outcomes are **independently VERIFIED and receipt-bound** to the original
   decision: the recommendation → committed receipt → ACTIONED → counted
   VERIFIED join on #638 (comment 7662884370), or the durable credit record
   once built. Activity, dispatch, unconfirmed or `agent_action_outcomes`-only
   rows are excluded.
3. Tenant-local only. No cross-org pooling, transfer or shared prior.
4. Source binding matches the original write (connector, environment, account,
   record): the A9 check. Rows failing it are excluded, not repaired.
5. Personal data is minimised to the features the model declares. Retention
   follows the org's consent and deletion requests.

**Per-metric decisions** (founder decision 2026-12-18). Each metric is measured
and decided separately: the first decision per original action, metric and
source record is final for that metric only. One receipt may therefore be a
failure on one metric and a success on another. Within any one cohort a plan
reads (one metric, one workspace) there is exactly one vote per receipt; a
receipt carrying two different votes in the same cohort counts for nobody.

## 3. Splits

- Chronological: train strictly before holdout; holdout window fixed before any
  training on it.
- Entity-disjoint: no deal, ticket, account or recommendation appears on both
  sides (closes the entity-overlap gap found on #638, comment 7663353998).
- The holdout id list is hashed and the hash posted before training.

## 4. Preregistered metrics and thresholds

Fixed before any benchmark run. Changing them requires a new preregistration
version posted before the run.

| Model / component | Primary metric | Pass threshold | Required comparison |
|---|---|---|---|
| `agentic_planning` (decision ranker) | Holdout AUC on verified binary outcome | ≥ 0.60 with 95% CI lower bound > 0.50 | Beats the existing heuristic/default policy on the same holdout |
| Recommendation influence (any component) | Verified objective attainment rate, with vs without the component | Difference with 95% CI excluding 0, in favour | Matched ablation: same inputs, tools, permissions, budget, pinned versions |
| Calibration (any probability output) | Expected calibration error | ≤ 0.10 | Reported with reliability diagram |
| `query_clusterer` | Selection change rate and verified-outcome delta, cluster vs base segment | Delta CI excludes 0, in favour | Rows-withheld control (the #638 harness) |

Minimum sample: 200 verified outcomes per org-model holdout, both classes
present. Below that, the result is **INSUFFICIENT EVIDENCE**, never a pass.
Deal-loss stays abstention-only.

## 5. Run protocol

1. Custodian posts the preregistration version, cohort manifest hash and
   holdout hash.
2. Model trains on the train side only; predictions on holdout ids are frozen
   and their hash posted.
3. Label holder releases labels; the harness scores; the label holder checks
   the score independently.
4. Evidence manifest: source SHA, dependency and model versions, dataset
   hashes, run ids, sample counts, feature flags, baselines, ablations, failure
   cases, independent sign-off. No mixed-head results.

## 6. Promotion

Owner decision (#638): no separate promotion approval. User governance is the
security framework. An org's current consent under `training_consent` authorises
training, and the registry's champion/challenger gate (held-out metric, AUC > 0.5
for a first version; at least as good as the champion afterwards) decides
deployment. This is an owner-approved scope change to the Master Plan's
explicit-promotion requirement.

What still applies: revocation or pause stops training and use (including
persisted outputs, e.g. the `query_clusterer` fix held on #638). The
verified-outcome admission rule in §2 item 2 is enforced by the catalog trainer
for `agentic_planning` and `world_model` (founder decision 2026-12-18): an
`agent_action_outcomes` row is used only when its run and record hold a
VERIFIED, receipt-bound decision whose receipt is still committed, and nothing
is trained when that cannot be established
(`backend/tests/ml/test_catalog_trainer_verified_outcomes_only.py`). Consent
remains the first gate; this adds no evidence of lift.

## 7. What is still missing

- Real consented, verified outcomes: none qualify today, because the verified
  join has no durable credit record and A9 source binding is open.
- Customer orgs willing to consent to evaluation use.

Until these exist, every Decision Genome lift or learning claim is
**NOT RUN**.
