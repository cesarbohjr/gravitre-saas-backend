# M1 evidence reconciliation — 2026-12-16

Decision: **HOLD — M1 not certified.** Candidate `e05c3b63802827af57bf135945ae0da0c3c2c219`, tree `158eb0fa1c151fa158183856a705420f7d8e61e9`. This is a test-only successor of `5d89743cde4398edd6c8a0ea117690b445905adc`, which already contains the receipt readback and dated objective lifecycle changes. No protected branch or production release is authorized.

| Gate | Observed evidence | Disposition for candidate |
| --- | --- | --- |
| Backend regression | [Run 49885186576](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49885186576), predecessor bf814825; four completed shard artifacts contained 8,034 cases, 17 skips, zero recorded pytest errors | Incomplete; prior evidence reference only; no skip waiver |
| Consolidated objective lifecycle | [Run 49894118436](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49894118436), predecessor 5d89743; 43 passing, one stale test assertion (target was 200, attribution asserted 100) | Corrected fixture; [new pinned run 49894914338](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49894914338) pending |
| Dated objective scheduler + database | [Run 49892834885](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49892834885), predecessor 372fd83; 45 passed | Reference only; exact successor evidence required |
| Signed-in governed approval / restart recovery | [Run 49893061950](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/49893061950), predecessor 97e0980; approve mechanics passed, adaptive gate failed; crash still running as of checkpoint | Open; same-candidate signed-in evidence required |
| Nexus historical capability evidence | Prior historical fixture reconciliation on bf814825; structurally consistent, historical reference only, gate not closed; 48 declared source drifts | Open; matched current evaluations required; paid evaluations not authorized |
| Freshservice, Front, Voice and remaining Master Plan acceptance | Prior results cannot be promoted by ancestry alone | Open until exact successor evidence and independent review |

### Regression skip investigation

The four completed shards had pytest exit 0 and no reported assertion errors; strict workflow exit 1 reflects skipped coverage. The exact reasons found in test definitions include disposable MSP stack configuration, database DSN, local project directory, provider sandbox opt-in/owner-provided test credentials, and HubSpot v4 catalog availability. These are evidence gaps, not passes. The registered reducer keeps missing, duplicate, foreign, skipped and failed reports separate; a complete exact inventory remains mandatory.

### Objective target semantics

The original signed-in sentence “Increase sales next month” established a metric definition and dated window but no numeric target. Its recovery artifact confirms the mechanics of approval, a single provider mutation, receipt readback, post-write step completion and no duplicate credit. It did not establish a below-target revision or terminal verdict. Do not infer or insert a numeric target for this original sentence; exercise the agreed numeric target in a separate, clearly labeled synthetic signed-in acceptance case. The synthetic lifecycle test is not a substitute for signed-in dispatch or a live tenant.

### Closure rule

Use only matching commit/tree evidence in the final register. No skipped or missing gates are silently waived. Historical or predecessor evidence may guide diagnosis only. Keep independent review separate from engineering and do not expand autonomy, spend on paid models or deploy while M1 is held.
