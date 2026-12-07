# Objective contracts: CR-3 activity, CR-7 replay, CR-1 resolution

Status: **proposed by Front (Claude), 2026-12-07.** Needs Codex (Core) agreement, coordinated by Algo.
Front already reads the CR-3 and CR-7 shapes below and fails closed while Core does not send them.
Nothing here asks Core to change authorization, Nexus learning or Voice transport.

## CR-3: one route for an objective's approvals, runs and results

### Decision

Front has dropped its three separate reads (`/objectives/{id}/runs`, `/approvals` and `/outcomes`). Core never served them. There is one authoritative read instead: an `activity` block on the existing

```
GET /api/goals/objectives/{objective_id}/progress
```

Reasons:
- The progress page already polls this route, so activity adds no new route and no new auth surface.
- Org scoping stays the same as today (`_objective_org(org_id)` plus `load_objective`).
- `objective_progress` already reads `play_business_results` filtered by `metadata.objective_id`.

### Response addition

```jsonc
{
  // ...the existing objective_progress fields, unchanged...
  "activity": {
    "runs": [
      { "playRunId": "prun_81", "playKey": "sla-rescue", "status": "pending_approval",
        "startedAt": "2026-12-07T08:00:00Z", "finishedAt": null }
    ],
    "approvals": [
      { "id": "apr_81", "title": "Escalate 4 tickets nearing breach" }
    ],
    "outcomes": [
      { "outcomeId": "out_74a", "playRunId": "prun_74", "verificationStatus": "verified",
        "confidence": 0.92, "value": 3, "verifiedAt": "2026-12-06T09:00:00Z",
        "sourceUrl": "https://example.freshservice.com/a/tickets/123" }
    ]
  }
}
```

Rules Front relies on:
- **All three lists or none.** If any list is missing, Front treats the whole block as unavailable and points to Activity and Approvals. It never treats a missing list as an empty one.
- **`runs[].status`** is the Play run status in lower case: `pending`, `pending_approval`, `running`, `completed`, `failed`, `cancelled`. A `completed` run is shown as "Steps finished". It is never shown as the objective moving.
- **`outcomes[].verificationStatus`** is one of `verified`, `awaiting_verification`, `failed` or `not_verified`. A value is displayed only when the status is `verified`.
- **`sourceUrl`** is shown only when it is `https://`.
- **Rows missing an identifier are dropped**: `playRunId` or `playKey` for runs, `id` for approvals, `outcomeId` or `verificationStatus` for outcomes.
- **Tenancy.** The block covers only rows in the objective's own org. A cross-org objective id keeps today's 404.

### Core change needed (Codex)

1. **Link runs to the objective.** `POST /objectives/{id}/execute` → `run_play(...)` should write `objective_id` into the play run's `metadata`. Today it is written only on `play_business_results`. Without this, runs cannot be filtered per objective.
2. **Build the block in `objective_progress`.** Fill the three lists:
   - `runs`: play runs where `metadata.objective_id` matches (newest first, bounded, for example 50);
   - `approvals`: pending approvals whose run is in that set;
   - `outcomes`: the `play_business_results` rows already read there.
3. **Tests.**
   - An org-isolation test: another org's objective id → 404, and no rows leak.
   - A test that a completed run with no verified result still yields no `value`.

### Front status

- **Adapter:** `apps/web/lib/objectives/objective-activity.ts` (`activityFromProgress`).
- **Section:** `apps/web/components/objectives/objective-activity-section.tsx`. It takes `progress.activity` and makes no network calls of its own.
- **Tests:** `__tests__/lib/objective-activity.test.ts` and `__tests__/gravitre/objective-activity-section.test.tsx`.
- **Browser check:** the `obj_meetings` shot fixture has the block and renders it. The `obj_msp_sla` fixture, generated from Core's real planner, has no block and shows the fallback. In both cases the browser made zero requests to the three old routes.

## CR-7: original-run replay on execute

The request is unchanged. Front sends `Idempotency-Key: <uuid>` on `POST /objectives/{id}/execute`. The key is reused only to retry an attempt whose outcome is unknown: a network failure, a timeout (408) or a 5xx.

Proposed Core behaviour:

| Case | Core response | Front shows |
|---|---|---|
| New key | `200`, today's `ObjectiveExecution` | "N runs started" |
| Same key, first attempt finished | `200`, the **original** body plus `"replayed": true` | "Your earlier attempt already started these steps. Nothing new was started." |
| Same key, first attempt still in progress | `409 {"detail": "...", "attemptKey": "...", "playRunIds": [...]}` | Core's detail. The key is cleared. |
| New key while runs from an earlier execute are still pending | `409` as above (optional) | Core's detail |

Front is ready for `replayed: true`: see `objective-plan-actions.tsx` and its test "says a replayed attempt started nothing new". Front makes no claim about duplicates until Core honours the key. Retries remain manual, with a warning to check runs first.

## CR-1: canonical resolution of legacy goals

Front still sends new goals to `/objectives/new`. Legacy goals stay read-only in the wizard. Nothing creates an objective silently.

Proposed shapes. Both run in the caller's org only.

```
POST /api/goals/{goal_id}/objective-preview   → 200 ObjectiveBrief + {"goalId", "existingObjectiveId": string|null}
POST /api/goals/{goal_id}/promote             body {"metricKey", "target"?, "confirm": true}
                                              → 201 {"objectiveId", "goalId", "created": true}
                                              → 200 {"objectiveId", "goalId", "created": false}  (already promoted: same id, no duplicate)
```

- **Preview** uses the same `plan_objective` brief that `/objectives/new` renders, so Front can reuse the same clarify, solution and run-preview components. Preview saves nothing.
- **Promote** is idempotent per `goal_id`. A second promote returns the existing objective (`created: false`) and never makes a second objective.
- **`existingObjectiveId`** in the preview lets Front link to the existing objective instead of offering promote again.

Front will build this as soon as Core agrees: about one increment, reusing the components above.
