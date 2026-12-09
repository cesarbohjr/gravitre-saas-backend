# M1 joined capture: the fields the Front harness reads

**Harness:** `apps/web/lib/m1-consumer-view.ts` at `319f61ad7` and later (`m1EvidenceReport`, `m1FixtureViolations`, `m1OutcomeProof`).

**Changes since `front-s-9035049`:**
- one Goal, workspace, environment UUID, run and receipt across every stage;
- request provenance recorded at the source;
- the wrong-workspace refusal is read from the actual Voice WebSocket;
- the UTC and Vancouver runs stay separate.

The new fields are marked **(new)**.

**Purpose:** this lists exactly what the harness needs from a joined capture. A missing field is reported by name; it never passes silently.

**Front does not add fields to Core.** The Goal and receipt names below are the ones Core's Goal response already uses. If the Voice projection carries them somewhere else, or under other names, Core should say where and Front will read them there.

## Fixture

| Field | Required |
|---|---|
| `provenance` | `"joined"` |
| `timeZone` **(new)** | `"UTC"` or `"America/Vancouver"`. One fixture is **one** run on **one** clock. Submit the UTC and Vancouver runs as two fixtures; they are never merged. |
| `source` | The source SHA or ID the captures came from |
| `stages[]` | **Exactly one** stage per phase: `before_measurement`, `after_attestation`, `after_replay`. All stages belong to **one run**. |
| `refusals[]` | At least one `{ case: "wrong_workspace", capture }` from another workspace. Over HTTP, answered 401, 403 or 404. **When the Voice transport is a WebSocket, a wrong-workspace refusal captured on the socket is required (new).** See "WebSocket refusal" below. An optional `wrong_environment` case may be added. |

## Per stage

| Field | Required |
|---|---|
| `scope` | `{ orgId, environment }` of the run. **`environment` must be Core's environment UUID (new)**; a name such as `production` or an empty string is refused. |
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
| `context.method`, `context.path`, `context.capturedAt` | As sent. **`capturedAt` is written on the fixture's clock (new):** ends in `Z` or `+00:00` for UTC, and `-08:00` or `-07:00` for Vancouver. |
| `context.requestId` **(new)** | The request ID recorded **at the source** when the request was sent. The same request captured twice is refused. Producer: the capturing harness. |
| `context.recordedBy` **(new)** | Who recorded the capture (harness name and version). Producer: the capturing harness. |
| `context.transport` **(new)** | `"http"` or `"websocket"` |
| `status` | `200` for stage captures |

## Goal capture body (Core's progress response)

| Field | Required |
|---|---|
| `objectiveId` | Equal to `originatingGoalId` |
| `linkedRecords.runs[]` | Lists `runId`. After attestation, it also lists the run's `verifiedOutcomes[]` with `outcomeId`, `receiptId`, `verifiedAt` and `result`. |
| `attributedToObjective` / `attributionStatus` | As Core returns them |

The harness also requires the outcome to be credited exactly once: unknown before measurement, credited after attestation, unchanged after replay, and only in the originating Goal. `m1OutcomeProof` reports this separately from capture validity.

### Across stages (new)

- All stages name **one** run, **one** originating Goal, **one** workspace and **one** environment.
- The captures are in time order: a later stage was captured after the earlier one finished.
- The after-replay Voice answer names the **same receipt** as the after-attestation answer.
- If the Voice body states `environmentId` or `environment_id`, it equals the stage environment.

## WebSocket refusal (new)

Voice's WebSocket endpoint accepts the socket and then refuses (`backend/app/routers/pipecat_voice.py`). Record what the socket actually sent. Don't record an HTTP status: one recorded on a WebSocket refusal is itself refused.

| Field | Required |
|---|---|
| `capture.context` | As for every capture, with `transport: "websocket"` and the other workspace's `orgId` |
| `capture.websocket.frames[]` | The frames as received. One must be `{"type":"error","error":...,"error_class":"forbidden"}` (or `"auth"`). After it, there is no content frame. |
| `capture.websocket.closeCode` | `1008` |
| `capture.status` | **Absent** |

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

## What Algo's untouched captures (`2691874d8`) prove and lack

**79ce705:** NOT AVAILABLE to Front. These results come from the untouched `2691874d8` captures. Full output: `evidence/t1-consumer-check-2691874d8.txt`.

**Outcome:** before measurement `unknown`; after attestation `measured:1` (**1 credit**); after replay **+0**. The Goal bodies alone prove the outcome pattern.

**Evidence: no stage verifies.** For each missing field, the field and its producer:

| Missing or wrong | Field | Producer |
|---|---|---|
| The Voice run is `bfa335b8-…`, not the Goal run `206d6e38-…` | Voice `runId` for the Goal run | Core business-outcome readout presented by the assistant and Voice |
| No Goal named | `objectiveId` (or `goalId`) on the Voice answer | same |
| No receipt named (after attestation and after replay) | `receiptId` on the Voice answer | same |
| No capture context on the Goal or Voice captures | `context.{captureId, requestId, recordedBy, transport, authenticated, orgId, environment, method, path, capturedAt}` | the capturing harness (Algo) |
| Environment is not a UUID (it is empty) | `scope.environment`, Core's environment UUID | the capturing harness, from Core's environment record |
| No fixture clock | `timeZone` | the capturing harness |
| No wrong-workspace refusal | `refusals[wrong_workspace]`; on the WebSocket, frames and close code | the capturing harness against Voice transport (Algo) |
| The wrong-environment refusal has no context | `refusals[wrong_environment].capture.context` | the capturing harness |

Front added none of these fields, and joined acceptance is **not** marked green.

## Front check once the capture arrives

```
M1_JOINED_FIXTURE=/path/to/joined.json pnpm --dir apps/web exec vitest run __tests__/gravitre/m1-consumer-view.test.ts
```

Then render the Goal ledger and Voice outcome from that fixture on desktop and phone.
