# Pre-breach SLA intake for M1

**Empty kit.** No source is authorized by this file. Zero independently verified records at creation. Use the [review sheet](m1-sla-review.csv) only inside storage already approved for the contributing organization. Never commit a filled sheet, put it in Actions, or send it to a model. No ticket bodies, URLs, names, email addresses, raw record keys or credentials. Keep the re-identification table and signed evidence with the source custodian.

## One historical source

Request one frozen historical export from the custodian of **one** authorized ServiceNow workspace, covering one resolution SLA definition and its incident history. First obtain written scope covering this use, the time window, independent reviewers, retention and withdrawal. Without it stop. Public availability is insufficient. The published [UCI 498 fields](https://archive.ics.uci.edu/dataset/498/incident+management+process+enriched+event+log) include an SLA result but no original deadline. Do not infer it from the result, priority, duration or resolution time.

1. The custodian freezes an eligible population **before inspecting labels**. Take one observation per distinct ticket at its first recorded operational decision while open after SLA attachment. Use an event known at that instant, never choose the last decision before resolution. Retain excluded counts and reasons. Require a completed immutable observation window and reconcile unresolved or censored cases before interpreting performance.
2. Join the original [Task SLA](https://www.servicenow.com/docs/r/it-service-management/service-level-management/r_TaskSLATable.html) instance to the same incident, policy history and immutable as-of snapshot. Use **Original breach time** at first attachment, never pause-adjusted Planned end time. Verify the deadline was known at the decision. Verify the stop event is an actual resolution in incident history. Quarantine ambiguous, reset, cancelled, reopened, boundary-tied or missing cases without relabeling them. If original records cannot establish these facts, leave the task open.
3. Use pseudonymous, stable references only. The custodian retains the source export digest, mapping and signed scope. Record timestamps as UTC ISO 8601 with seconds and trailing Z. Populate the exact header, one line per ticket. No free text.

| Sheet fields | Required evidence |
| --- | --- |
| org_id, workspace_id, source_system_ref, consent_ref | One approved organization, workspace and instance. Check current scope and withdrawal before use and again before reporting. |
| protocol_ref, model_version, cutoff_at, preparer_ref, analyst_ref | Same sealed protocol, immutable model identifier, evaluation boundary and accountable people throughout. Never use a floating model alias. |
| entity_id, source_ref, deadline_ref, outcome_ref, snapshot_ref | Stable ticket alias and distinct resolvable source links for the case, original target, actual resolution event and as-of evidence. Check a one-to-one case and SLA join. |
| attached_at, deadline_available_at, original_deadline_at, observed_at, resolved_at, outcome_observed_at | Attachment, when the original target became known, that target, decision, actual resolution, and when that result was independently available. Decision must precede both resolution and deadline. |
| Five numeric features and each matching *_available_at | From the [risk contract](gravitre-ml-phase1-status.md#risk-data-contract). Freeze definitions, units, lookback and source versions. For each feature use the latest availability time of all its inputs and computation. No later backfill, future resolution, or zero substitution. |
| expected_output, synthetic, label_source, reviewer_ref, reviewed_at, attestation_ref | A human independent of preparation and analysis verifies each source against the frozen protocol, blinded to scores. Enter 1 for resolved after the original target or 0 for before, false only for authentic history and human_reviewed only after review. Do not use a current breach flag alone. |

**Reviewer attestation template** (sign inside the approved evidence store). “I independently checked the scoped original SLA, pre-decision availability of all five features, ticket identity and resolution time against the source. I reviewed the label without seeing predictions. My signed bundle binds the protocol, export and row digests, review time, reviewer identity and exceptions.” Resolve each attestation reference independently. A typed assertion does not verify consent or source authenticity. Re-review any changed row.

## Freeze before evaluating

- Before examining outcomes, seal the decision rule, population and dates, cutoff, eligibility, model/version and warning threshold, comparator, scoring criteria and exclusion handling in the protocol. Proposed fixed baseline for this worksheet only: warn when **60 minutes or less** remain to the original deadline at that same decision. No threshold tuning on the holdout. Record the owner's approved criteria before scoring. This proposal changes no product threshold.
- Keep observations on or after the cutoff in independent custody, disjoint by ticket from all development, calibration and training. Purge earlier observations with results unavailable before the cutoff and log exclusions. For a new model, target at least 60 reviewed **history** rows after purging plus a separate later holdout, both with both classes. This is the intake target for that training path. The [M1 requirement](M1_ACCEPTANCE_CHECKLIST.md#mandatory-m1-task-pre-breach-sla-decision-effectiveness) remains at least 60 reviewed labels and independent chronological evaluation. The [trainer's internal split and calibration](../../backend/app/ml/bound_risk_training.py) must separately pass. They cannot replace the independent evaluation.
- The custodian seals the cohort and ordered split digests. The analyst receives only historical inputs available at decision time for each held-out case, with opaque join keys. Freeze predictions from the real ticket decision path and baseline before an independent reviewer joins outcomes. Report paired warning lead in minutes (deadline minus warning time, zero for missed breaches), missed breaches, false alerts per nonbreach, denominators and abstentions. A proposed usefulness rule is higher mean lead across **all** breaches with no increase in missed breaches or false-alert rate. Missing classes or incomplete coverage are inconclusive. Retain the exact build and independent verdict. No score is computed here.

## Offline structural check

Run only in the authorized private workspace with Python 3.11+ and the custodian's local copy. No upload, database, provider, training or permission changes.

```sh
python3 -I -B scripts/ci/check_sla_intake.py < reviewed.csv
```

A nonzero exit blocks that batch. STRUCTURE_ONLY counts declared rows. The tool cannot authenticate people, resolve private references, verify independence, prove feature provenance or check model readiness. The custodian must do those checks, including checking holdout IDs against prior datasets and validating the original source timestamps. Keep exceptions and signed counts in the approved workspace. Publish only privacy-safe aggregate evidence.

For a separately authorized training import, map **history only** to the existing organization-scoped model binding with purpose=training, schema_version=1, model_name=sla_breach_predictor and target_definition=sla_breached. Serialize entity_id, observed_at, outcome_observed_at and the five numeric features under features as JSON input. Keep expected_output as a string and metadata.synthetic as boolean false with metadata.label_source and metadata.source_ref. Preserve the signed provenance separately. Never import the independent holdout. This sheet does not create a binding or authorize training.
