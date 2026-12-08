/**
 * M1 consumer view: what Goals, the approval UI and the assistant (text and Voice share it) show
 * for one run, built only from Core's own answers and the same functions the screens use.
 *
 * A fixture stage holds, for one workspace and environment:
 * - `goals`: Core's progress response for each Goal in scope (`GET .../progress`), keyed by Goal id;
 * - `executeResponse`: Core's answer to Approve (`POST /api/assistant/conversation/{id}/execute`),
 *   when the stage is after approval;
 * - `taskState`: Core's conversation `task_state`, including `lifecycle_envelope`.
 *
 * Nothing here adds information Core didn't publish: no per-run measurement, no deciding user,
 * no revoked state. A run's measured value exists only as Core's per-Goal total.
 */
import { attributedValue, buildLedger, RUN_LABEL, type AttributedValue, type RunKind } from "@/lib/goals/outcome-ledger"
import { describeApproveAnswer, type ApproveAnswer } from "@/lib/assistant-approve-outcome"
import { deriveAiRuntimeState, type AiRuntimeState } from "@/lib/gravitre-ai-runtime-state"
import { deriveGravitreHelperPresence, GRAVITRE_HELPER_PRESENCE_COPY } from "@/lib/gravitre-ai-presence"
import type { ObjectiveProgress } from "@/lib/api"
import type { ChatExecutionResult, ChatPendingTask } from "@/components/gravitre/assistant/chat-execution-panel"

export type M1Stage = {
  label: string
  scope: { orgId: string; environment: string }
  runId: string
  originatingGoalId: string
  metricKey: string
  goals: Record<string, Pick<ObjectiveProgress, "attributedToObjective" | "attributionStatus" | "linkedRecords">>
  executeResponse?: ApproveAnswer | null
  taskState?: Record<string, unknown> | null
  pendingTask?: ChatPendingTask | null
}

export type M1Fixture = {
  /** "mock" for Front-made fixtures; "joined" only for Algo's execution-produced fixture. */
  provenance: "mock" | "joined"
  source: string
  stages: M1Stage[]
}

export type GoalView = {
  goalId: string
  runRows: { kind: RunKind; label: string }[]
  total: AttributedValue
}

export type M1View = {
  goals: GoalView[]
  /** Goals listing the run. */
  goalsWithRun: string[]
  approveOffered: boolean
  runtime: AiRuntimeState
  /** The badge text the assistant (and Voice, which shares it) shows. */
  assistantLabel: string
  /** Success toast and "Task completed" notification: only for a Core-confirmed result. */
  announcesCompletion: boolean
}

export function buildM1View(stage: M1Stage): M1View {
  const goals: GoalView[] = Object.entries(stage.goals).map(([goalId, progress]) => {
    const rows = buildLedger(progress.linkedRecords).filter((r) => r.runId === stage.runId)
    return {
      goalId,
      runRows: rows.map((r) => ({ kind: r.kind, label: RUN_LABEL[r.kind] })),
      total: attributedValue(progress, stage.metricKey),
    }
  })
  const envelope = stage.taskState?.lifecycle_envelope as Record<string, unknown> | undefined
  const executionResult: ChatExecutionResult | null = stage.executeResponse?.execution_result
    ? { ...(stage.executeResponse.execution_result as ChatExecutionResult), lifecycle_envelope: envelope ?? null }
    : envelope
      ? { lifecycle_envelope: envelope }
      : null
  const pendingTask = stage.executeResponse ? null : stage.pendingTask ?? null
  const presence = deriveGravitreHelperPresence({
    conversation: null,
    approval: { pendingTask, executionResult, confirmExecuting: false } as never,
    voice: null,
  })
  const runtime = pendingTask
    ? "needs_approval"
    : deriveAiRuntimeState({ status: "ready", executionResult })
  const answer = stage.executeResponse
    ? describeApproveAnswer({ ...stage.executeResponse, task_state: stage.taskState ?? stage.executeResponse.task_state })
    : null
  return {
    goals,
    goalsWithRun: goals.filter((g) => g.runRows.length > 0).map((g) => g.goalId),
    approveOffered: Boolean(pendingTask),
    runtime,
    assistantLabel: GRAVITRE_HELPER_PRESENCE_COPY[presence].label,
    announcesCompletion: answer?.confirmedComplete === true,
  }
}

/** The M1 rules that hold at every stage. Returns the broken ones (empty when all hold). */
export function m1Violations(stage: M1Stage, view: M1View = buildM1View(stage)): string[] {
  const out: string[] = []
  if (view.goalsWithRun.some((g) => g !== stage.originatingGoalId))
    out.push(`run ${stage.runId} is listed outside its originating Goal: ${view.goalsWithRun.join(", ")}`)
  for (const goal of view.goals) {
    if (goal.runRows.length > 1) out.push(`run ${stage.runId} appears ${goal.runRows.length} times in ${goal.goalId}`)
  }
  return out
}

const totalKey = (v: AttributedValue) => (v.state === "unknown" ? "unknown" : `${v.state}:${v.value}`)

/**
 * Rules across the stages of one run: the result is credited once, only to the originating Goal,
 * only after the run is verified, and nothing else moves.
 */
export function m1FixtureViolations(fixture: M1Fixture): string[] {
  const out: string[] = []
  const views = fixture.stages.map((stage) => ({ stage, view: buildM1View(stage) }))
  for (const { stage, view } of views) for (const v of m1Violations(stage, view)) out.push(`${stage.label}: ${v}`)
  const ids = new Set(fixture.stages.flatMap((s) => Object.keys(s.goals)))
  for (const goalId of ids) {
    const totals = views.map(({ stage, view }) => ({
      stage,
      total: view.goals.find((g) => g.goalId === goalId)?.total,
      verified: view.goals.find((g) => g.goalId === goalId)?.runRows.some((r) => r.kind === "verified") ?? false,
    }))
    let changes = 0
    for (let i = 1; i < totals.length; i++) {
      const before = totals[i - 1].total
      const after = totals[i].total
      if (!before || !after || totalKey(before) === totalKey(after)) continue
      // Withholding a measurement isn't a credit: moving to unknown or partial is reported, not counted.
      if (after.state !== "measured") continue
      changes++
      const stage = totals[i].stage
      if (goalId !== stage.originatingGoalId) out.push(`${stage.label}: total moved in ${goalId}, which is not the originating Goal`)
      else if (!totals[i].verified) out.push(`${stage.label}: ${goalId} total moved before the run was verified`)
    }
    if (changes > 1) out.push(`${goalId}: total was credited ${changes} times for one run`)
  }
  return out
}
