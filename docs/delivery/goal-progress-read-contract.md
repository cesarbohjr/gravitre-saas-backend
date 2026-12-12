# Governed Goal progress read (chat and Voice)

Core contract for the read-only assistant tool `assistant_objective_progress`
(display name `getObjectiveProgress`). Voice and chat call it through the same
`ToolRegistry`. The Goals page calls `GET /api/goals/objectives/{id}/progress`.
Both go through one gate, `app/services/objective_progress_read.py`, so they
can't disagree about what a workspace may read.

Evidence is fixture-only. It is not certification and makes no claim about a
live provider or production.

## Call

- Arguments: `{"objectiveId": "<uuid>"}`. With no `objectiveId`, the tool lists
  up to 10 Objectives this workspace may read, as
  `objectives: [{objectiveId, statement, status}]`.
- Offered in the `standard`, `reasoning` and `agent` modes. It is **not**
  offered in `fast` mode, which serves Voice's light and medium turns. See
  "Open seam" below.
- Read-only: `is_write_action("assistant.objective_progress")` is false and the
  call writes no rows.

## Authorization: who, where, when

The tool reads from the turn's `ToolContext` and never from model arguments:

| Check | Source | Refusal (`error_code`) |
|---|---|---|
| Inside a conversation turn | `ctx.turn_id`, or the bound turn attribution | `no_current_turn` |
| A signed-in, current member of the org | `ctx.actor_id` must be a user id with an `organization_members` row in `ctx.org_id`. `system` and agent actors are refused. | `actor_not_authorized` |
| The Objective is in this org and environment | The same rule as the Goals route: a bound Objective needs its plan bound to the same environment, and that environment active under `ctx.environment_name` | `objective_not_found` (this code also covers an unknown or non-UUID id, so it never reveals whether the Objective exists) |
| Not a promoted Objective | A promotion record holds measurement | `measurement_unavailable` (the route returns 409 for this case) |

A refusal returns `success: false` with `error_code` set to the refusal and
`result: {error, refusal, scope}`. It carries no numbers: no states, `current`,
`target` or `metrics`.

## Result

```
objectiveId, statement, status, metricKey, target, period,
current, currentStatus, remaining, metrics,
attributedToObjective, actionsAwaitingVerification, measurementsAwaitingVerification,
measurementsClosedWithoutCredit, verifiedWithoutReceipt,
resultStates, truthRule,
scope: {environment, conversationId, turnId, readAt, cached: false}
```

Keep these states apart. Never add them together or speak one as another:

| Field | Meaning | How to say it |
|---|---|---|
| `attributedToObjective` | `{metricKey: amount}` re-read from the source system and credited through a same-run durable receipt | A verified result for this Objective |
| `actionsAwaitingVerification` | Count of this Objective's actions with at least one required measurement not yet decided | "Still being confirmed". Never "done" or "improved". |
| `measurementsAwaitingVerification` | Count of those still-due measurements | "N measurements still being confirmed". |
| `measurementsClosedWithoutCredit` | Count of measurements decided with no credit: failed, inconclusive (window closed), or already claimed by another action | Final, not pending. Never "still being confirmed". |
| `verifiedWithoutReceipt` | Count of verified movements with no same-run receipt | Real, but not credited to this Objective |
| `current` | The independently measured business metric | Where the metric stands, not what this Objective caused. `null` means unknown, never zero. |

`plan` and `planHistory` are left out of the assistant result.

### Pending is per action and per measurement

The outcome ledger only appends, so an action's `ACTIONED` row stays after its
decisions are written. Each action owes one measurement per source record and
per contribution of its verification recipe. The Freshservice ticket recipe owes
five: `tickets_resolved`, `tickets_resolved_within_sla`, `tickets_rescued`,
`mttr` and `mtta`.

- A decision clears only its own measurement. A credited measurement never
  clears another that is still due.
- An action leaves "awaiting" only when every required measurement is decided:
  verified, failed or inconclusive.
- An action whose requirements can't be read (no candidates, unknown recipe)
  stays awaiting.
- A decision belongs to an action only through `verified_from_actioned_outcome_id`.
  A copied Objective id or receipt earns nothing.
- Credit needs the action's own receipt from the same run.

So the same read can truthfully say "credited 1 ticket within SLA" and "1
measurement still being confirmed" (for example `mtta`) about one action. They
describe different measurements and are never added together. `attributedToObjective`
includes every credited metric. The Goal's own metric is `metricKey`; which of
the other credited metrics to speak is a presentation choice for Voice.

Fixture: `backend/tests/db/test_objective_pending_per_measurement_pg.py`.

## Freshness

- The tool is never cached. A second call in the same turn sees new ledger rows.
- A result is valid only for the turn and conversation that read it.
  `progress_read_is_current(result, conversation_id=..., turn_id=...)` returns
  false for a refusal, for another turn and for another conversation.
- Voice should call it before speaking a number, and read again on a later turn
  rather than reuse an earlier result.

## Disposable fixtures

- `backend/tests/db/test_play_route_objective_credit_pg.py`: the registered
  Objective path (`POST /api/goals/objectives/{id}/execute`). It runs:
  1. A distinct-reviewer approval. The requester is refused with 403
     `requester`.
  2. The worker's governed write with its durable receipt.
  3. The real outcome finalizer and the independent measurement.
  4. A read through `assistant_objective_progress` with the same
     conversation and turn. That read matches the run's credited states, and
     the manual-run entry stays uncredited.
- `backend/tests/db/test_objective_progress_assistant_read_pg.py` covers:
  - The pending, credited and uncredited states, each compared with the route.
  - No cache.
  - Turn and conversation binding.
  - Listing.
  - Nine refusals with no numbers.
  - No writes.

Neither fixture drives browser Voice. The registered browser M1 journey belongs
to Integration.

## Open seam

Voice's light and medium turns run in `fast` mode, which offers only three
tools, so a spoken Goal question on those tiers can't reach this read. Fixing
that is a routing decision for whoever owns turn routing and the mode lists. It
could be a goal-progress escalation like the existing run-history and schedules
escalations in `agent_intelligence.py`, or adding the tool to `fast` mode. Core
has not made that change.

## Consumer example (signed-in client and assistant)

The values below come from one Freshservice ticket action of one Objective.
That action owes five measurements. "Before" is development before
`3974b89fe`; "after" is from `3974b89fe` onward.
`backend/tests/services/test_goal_progress_consumer_example.py` pins every
"after" block, so the example can't drift from the code.

### What changed

| Field | Status | Signed-in route | Assistant (chat/Voice) |
|---|---|---|---|
| `measurementsAwaitingVerification` | **new** | yes | yes |
| `measurementsClosedWithoutCredit` | **new** | yes | yes |
| `actionsAwaitingVerification` | same name, **new meaning**: actions that still owe at least one measurement (previously every `ACTIONED` row, even after credit) | yes | yes |
| `attributedToObjective`, `verifiedWithoutReceipt`, `current`, `target`, `remaining`, `metrics` | unchanged | yes | yes |
| `revisionId` | signed-in only, from Core's revision commit (branch `claude/magical-lovelace-b9p1wg`, not yet on development) | yes, once landed | **never** |
| `plan`, `planHistory` | unchanged | yes | **never** |
| `scope`, `resultStates` | unchanged shape; `resultStates` gains the two new keys | no | yes |

### 1. Partial measurement

Four of five measurements are verified; `mtta` has no decision yet.

```
before: attributedToObjective {tickets_resolved: 1, tickets_resolved_within_sla: 1, tickets_rescued: 1, mttr: 240}
        actionsAwaitingVerification 1, verifiedWithoutReceipt 0
after:  attributedToObjective {tickets_resolved: 1, tickets_resolved_within_sla: 1, tickets_rescued: 1, mttr: 240}
        actionsAwaitingVerification 1, measurementsAwaitingVerification 1,
        measurementsClosedWithoutCredit 0, verifiedWithoutReceipt 0
```

The action's number didn't change, but its meaning did. Before, the `1` was
the `ACTIONED` row itself. Now it is "one action still owes one measurement".
Say it as: credited results, plus "1 measurement still being confirmed". It is
one action, not two.

### 2. Terminal no-credit

The window has closed. `mtta` is INCONCLUSIVE and within-SLA is VERIFIED FAILURE.

```
before: attributedToObjective {tickets_resolved: 1, tickets_rescued: 1, mttr: 240}
        actionsAwaitingVerification 1, verifiedWithoutReceipt 0
after:  attributedToObjective {tickets_resolved: 1, tickets_rescued: 1, mttr: 240}
        actionsAwaitingVerification 0, measurementsAwaitingVerification 0,
        measurementsClosedWithoutCredit 2, verifiedWithoutReceipt 0
```

Before, this finished action still read as pending forever. Now nothing is
pending, and the two no-credit measurements are final. Never say "still being
confirmed" for them.

### 3. Fully credited

All five measurements are verified and credited.

```
before: attributedToObjective {tickets_resolved: 1, tickets_resolved_within_sla: 1, tickets_rescued: 1, mttr: 240, mtta: 15}
        actionsAwaitingVerification 1, verifiedWithoutReceipt 0
after:  attributedToObjective {tickets_resolved: 1, tickets_resolved_within_sla: 1, tickets_rescued: 1, mttr: 240, mtta: 15}
        actionsAwaitingVerification 0, measurementsAwaitingVerification 0,
        measurementsClosedWithoutCredit 0, verifiedWithoutReceipt 0
```

This is Voice's original finding: "credited" and "1 action still being
confirmed" for the same action. That reading is gone.

### Consumer rules

- Show or speak the three states separately and never add them together.
- If the UI shows a pending number, `measurementsAwaitingVerification` is the
  precise one. `actionsAwaitingVerification` is the per-action rollup.
- `attributedToObjective` holds every credited metric. The Goal's own metric is
  `metricKey`; showing only that one is a valid presentation choice.
- Assistant results are valid only for their turn (`progress_read_is_current`).

## Current revision for the signed-in client (`revisionId`)

`POST /api/goals/objectives/{id}/inputs/confirm` and a prepared
`POST /api/goals/objectives/{id}/execute` need `revisionId` to equal the
Objective's current plan revision. These responses return it:

| Response | `revisionId` |
|---|---|
| `POST /api/goals/objectives` | The revision just stored. |
| `POST /api/goals/objectives/{id}/replan` | The new revision. A replan that saved nothing returns the current one. |
| `GET /api/goals/objectives/{id}/progress` | The current revision. After a confirmation, this is the prepared revision that confirmation returned. |

- `inputs/confirm` also returns `revisionId` for the prepared revision it
  stored; that behaviour is unchanged.
- The value is a UUID string, or `null` when the store returned no row. The
  backend never guesses it from a later read.
- A superseded revision is refused. Confirmation answers
  `clarification_required` and stores nothing; a prepared execute answers 409.
  Re-read progress or replan, then retry.
- The chat and Voice tool keeps its fixed field list and doesn't carry
  `revisionId`. Confirming inputs is an admin action in the signed-in client.
- No authorization, storage or migration change: the routes keep their
  dependencies, and the id is the existing `goal_plans.id`.
- Tests: `tests/db/test_objective_revision_handoff_pg.py` (disposable
  PostgreSQL; registered create → progress → replan → stale refusal → confirm →
  progress → stale execute) and `tests/services/test_objective_revision_contract.py`.
