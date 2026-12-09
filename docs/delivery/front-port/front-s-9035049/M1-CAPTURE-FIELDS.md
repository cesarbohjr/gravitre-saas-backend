# M1 joined capture: the fields the Front harness reads

**Harness:** `apps/web/lib/m1-consumer-view.ts` at `fa4fb61c8` and later (`m1EvidenceReport`, `m1FixtureViolations`).

**Purpose:** this lists exactly what the harness needs from a joined capture. A missing field is reported by name; it never passes silently.

**Front does not add fields to Core.** The Goal and receipt names below are the ones Core's Goal response already uses. If the Voice projection carries them somewhere else, or under other names, Core should say where and Front will read them there.

## Fixture

| Field | Required |
|---|---|
| `provenance` | `"joined"` |
| `source` | The source SHA or ID the captures came from |
| `stages[]` | **Exactly one** stage per phase: `before_measurement`, `after_attestation`, `after_replay`. All stages belong to **one run**. |
| `refusals[]` | At least one `{ case: "wrong_workspace", capture }`. The capture is sent from another workspace and answered 401, 403 or 404. An optional `wrong_environment` case may be added. |

## Per stage

| Field | Required |
|---|---|
| `scope` | `{ orgId, environment }` of the run |
| `runId`, `originatingGoalId`, `metricKey` | The run, its Goal, and the Goal's metric |
| `goals[originatingGoalId]` | Exactly the Goal capture's `body`, unedited |
| `taskState` / `executeResponse` / `voiceOutcome` | Exactly the Voice capture's `body`, unedited, in the slot that matches `answerKind` |
| `evidence.phase` | One of the three phases |
| `evidence.goal` | A capture (see below) of `GET /api/goals/objectives/{goalId}/progress` |
| `evidence.voice` | A capture of the Voice/assistant answer, plus `answerKind` (`task_state`, `execute_response` or `outcome_readout`) |

## Every capture: context recorded by the capturing harness

Front never writes these fields.

| Field | Required |
|---|---|
| `context.captureId` | Unique. A capture reused for another stage is refused. |
| `context.authenticated` | `true` |
| `context.orgId`, `context.environment` | Equal to the stage scope (or deliberately different for a refusal) |
| `context.method`, `context.path`, `context.capturedAt` | As sent |
| `status` | `200` for stage captures |

## Goal capture body (Core's progress response)

| Field | Required |
|---|---|
| `objectiveId` | Equal to `originatingGoalId` |
| `linkedRecords.runs[]` | Lists `runId`. After attestation, it also lists the run's `verifiedOutcomes[]` with `outcomeId`, `receiptId`, `verifiedAt` and `result`. |
| `attributedToObjective` / `attributionStatus` | As Core returns them |

The harness also requires the outcome to be credited exactly once: unknown before measurement, credited after attestation, unchanged after replay, and only in the originating Goal.

## Voice capture body: where each identifier is read

| `answerKind` | Run | Goal | Receipt |
|---|---|---|---|
| `task_state` | `lifecycle_envelope.run_id` or `runId` | `lifecycle_envelope.objective_id`, `objectiveId`, `goal_id` or `goalId` | `lifecycle_envelope.receipt_id` or `receiptId` |
| `execute_response` | `execution_result.structured.runId`, `execution_result.artifacts[].metadata.runId`, `task_state.lifecycle_envelope.run_id` | The same objects: `objectiveId`, `objective_id`, `goalId`, `goal_id` | The same objects: `receiptId`, `receipt_id` |
| `outcome_readout` | `runId` | `objectiveId`, `objective_id`, `goalId` or `goal_id` | `receiptId` or `receipt_id` |

### Rules

- **Run:** every run ID stated equals the stage's run, and at least one is stated.
- **Goal:** every Goal stated equals the originating Goal, and at least one is stated at every stage.
- **Receipt:** every receipt stated is one the **same stage's** Goal response records for this run, so a receipt claimed before measurement fails. At least one receipt is required after attestation and after replay.
- **Workspace:** `orgId` or `org_id`, if stated, equals the capture's workspace.

## What the current Pipecat capture (`2691874d8`) lacks

The Voice readout `voice-front-dto.json` → `completed` falls short in four ways:

1. Its `runId` is `bfa335b8-…`, not the Goal run `identity.goalRunId`, so it is a different run.
2. It states no Goal (`objectiveId` or `goalId`).
3. It states no receipt (`receiptId`).
4. It has no capture context (`captureId`, `authenticated`, `orgId`, `environment`) and no per-stage captures.

The Goal capture (`goal-http.json`) has the before/after/replay bodies and a wrong-environment body. It has no capture contexts.

## Front check once the capture arrives

```
M1_JOINED_FIXTURE=/path/to/joined.json pnpm --dir apps/web exec vitest run __tests__/gravitre/m1-consumer-view.test.ts
```

Then render the Goal ledger and Voice outcome from that fixture on desktop and phone.
