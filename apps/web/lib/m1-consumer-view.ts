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
 * - `voiceOutcome`: Core's business-outcome readout that the assistant and Voice present, when there is one.
 *
 * Nothing here adds information Core didn't publish: no per-run measurement, no deciding user,
 * no revoked state. A run's measured value exists only as Core's per-Goal total.
 *
 * Evidence, not labels (M1 same-run gate). A fixture labelled "joined" proves nothing by itself.
 * Each required stage (before measurement, after attestation, after replay) needs its own captured
 * server responses, Goal and Voice/assistant, each with the capture context the capturing harness
 * recorded for the request it actually sent: authenticated, workspace, environment. Front never
 * writes that context. A response without it, from another scope, about another run or Goal,
 * reused from another stage, or with conflicting identifiers does not count. Wrong-scope requests
 * are kept as expected refusals.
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
  /** Core's business-outcome readout (the customer-facing Voice/assistant result card). */
  voiceOutcome?: Record<string, unknown> | null
  /** The captured server responses this stage is rendered from; required for joined acceptance. */
  evidence?: StageEvidence | null
}

/** Recorded by the capturing harness from the request it sent; never written by Front. */
export type CaptureContext = {
  captureId: string
  authenticated: boolean
  orgId: string
  environment: string
  method: string
  path: string
  capturedAt: string
}

export type ScopedCapture<T = unknown> = { context: CaptureContext; status: number; body: T }

export const M1_PHASES = ["before_measurement", "after_attestation", "after_replay"] as const
export type M1Phase = (typeof M1_PHASES)[number]

/** Which Core answer the Voice/assistant capture is: its task state, its Approve answer, or its result readout. */
export type VoiceAnswerKind = "task_state" | "execute_response" | "outcome_readout"

export type StageEvidence = {
  phase: M1Phase
  goal: ScopedCapture<Record<string, unknown>>
  voice: ScopedCapture<Record<string, unknown>> & { answerKind: VoiceAnswerKind }
}

/** A request sent from the wrong scope on purpose. Core must refuse it. */
export type RefusalEvidence = {
  case: "wrong_workspace" | "wrong_environment" | "wrong_member"
  capture: ScopedCapture<unknown>
}

export type M1Fixture = {
  /** "mock" for Front-made fixtures; "joined" only for Algo's execution-produced fixture. */
  provenance: "mock" | "joined"
  source: string
  stages: M1Stage[]
  /** Expected refusals for wrong-scope requests on the same run. */
  refusals?: RefusalEvidence[]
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

const text = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null)
const rec = (v: unknown): Record<string, unknown> | null => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null)

function sameJson(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b)
}

/** The run ids a Voice/assistant answer names, read only from where that kind of answer carries one. */
export function voiceAnswerRunIds(kind: VoiceAnswerKind, body: Record<string, unknown>): string[] {
  const ids = new Set<string>()
  const add = (v: unknown) => { const t = text(v); if (t) ids.add(t) }
  if (kind === "execute_response") {
    const result = rec(body.execution_result)
    add(rec(result?.structured)?.runId)
    for (const a of Array.isArray(result?.artifacts) ? result.artifacts : []) add(rec(rec(a)?.metadata)?.runId)
    const envelope = rec(rec(body.task_state)?.lifecycle_envelope)
    add(envelope?.run_id)
    add(envelope?.runId)
  } else if (kind === "task_state") {
    const envelope = rec(body.lifecycle_envelope)
    add(envelope?.run_id)
    add(envelope?.runId)
  } else {
    add(body.runId)
  }
  return [...ids]
}

/**
 * The Goal and receipt ids a Voice/assistant answer states, read from the same places as its run id.
 * Names follow Core's Goal response (`objectiveId`/`goalId`, `receiptId`), in camel or snake case.
 * Front adds no field: an answer that states neither is reported as missing them.
 */
export function voiceAnswerBindings(kind: VoiceAnswerKind, body: Record<string, unknown>): { goalIds: string[]; receiptIds: string[] } {
  const goals = new Set<string>()
  const receipts = new Set<string>()
  const read = (o: Record<string, unknown> | null | undefined) => {
    if (!o) return
    for (const k of ["objectiveId", "objective_id", "goalId", "goal_id"]) { const t = text(o[k]); if (t) goals.add(t) }
    for (const k of ["receiptId", "receipt_id"]) { const t = text(o[k]); if (t) receipts.add(t) }
  }
  if (kind === "execute_response") {
    const result = rec(body.execution_result)
    read(rec(result?.structured))
    for (const a of Array.isArray(result?.artifacts) ? result.artifacts : []) read(rec(rec(a)?.metadata))
    read(rec(rec(body.task_state)?.lifecycle_envelope))
  } else if (kind === "task_state") {
    read(rec(body.lifecycle_envelope))
  } else {
    read(body)
  }
  return { goalIds: [...goals], receiptIds: [...receipts] }
}

/** Workspace ids a response body states about itself; they must agree with the capture context. */
function bodyOrgIds(body: Record<string, unknown>): string[] {
  return [text(body.orgId), text(body.org_id)].filter((v): v is string => Boolean(v))
}

function contextProblems(label: string, capture: ScopedCapture<unknown> | null | undefined, scope: M1Stage["scope"]): string[] {
  if (!capture?.context) return [`${label}: no capture context, so it can't show which workspace it came from`]
  const c = capture.context
  const out: string[] = []
  if (!text(c.captureId)) out.push(`${label}: capture has no id`)
  if (c.authenticated !== true) out.push(`${label}: not an authenticated request`)
  if (c.orgId !== scope.orgId) out.push(`${label}: captured in workspace ${c.orgId || "(none)"}, not ${scope.orgId}`)
  if (c.environment !== scope.environment) out.push(`${label}: captured in environment ${c.environment || "(none)"}, not ${scope.environment}`)
  if (capture.status !== 200) out.push(`${label}: Core answered ${capture.status}, not a positive response`)
  return out
}

/** Problems with one stage's evidence. Empty means this stage's evidence holds. */
export function stageEvidenceProblems(stage: M1Stage): string[] {
  const ev = stage.evidence
  if (!ev) return ["no captured server responses"]
  const out: string[] = []
  out.push(...contextProblems("Goal response", ev.goal, stage.scope))
  out.push(...contextProblems("Voice/assistant response", ev.voice, stage.scope))
  const goalBody = rec(ev.goal?.body) ?? {}
  const objective = text(goalBody.objectiveId)
  if (objective !== stage.originatingGoalId) out.push(`Goal response is for ${objective ?? "(no Goal)"}, not ${stage.originatingGoalId}`)
  const listed = buildLedger(goalBody.linkedRecords as never).some((r) => r.runId === stage.runId)
  if (!listed) out.push(`Goal response doesn't list run ${stage.runId}`)
  if (!sameJson(stage.goals[stage.originatingGoalId], goalBody)) out.push("the Goal view isn't rendered from the captured Goal response")
  const voiceBody = rec(ev.voice?.body) ?? {}
  const runs = voiceAnswerRunIds(ev.voice?.answerKind, voiceBody)
  if (runs.length === 0) out.push("Voice/assistant response names no run")
  for (const id of runs) if (id !== stage.runId) out.push(`Voice/assistant response is for run ${id}, not ${stage.runId}`)
  for (const org of bodyOrgIds(voiceBody)) {
    if (ev.voice?.context && org !== ev.voice.context.orgId) out.push(`Voice/assistant response says workspace ${org}, but was captured in ${ev.voice.context.orgId}`)
  }
  const bound = voiceAnswerBindings(ev.voice?.answerKind, voiceBody)
  if (bound.goalIds.length === 0) out.push("Voice/assistant response names no Goal (objectiveId)")
  for (const g of bound.goalIds) if (g !== stage.originatingGoalId) out.push(`Voice/assistant response is for Goal ${g}, not ${stage.originatingGoalId}`)
  const runReceipts = new Set(
    buildLedger(goalBody.linkedRecords as never).filter((r) => r.runId === stage.runId).flatMap((r) => r.effects.map((e) => e.receiptId)),
  )
  for (const r of bound.receiptIds) {
    if (!runReceipts.has(r)) out.push(`Voice/assistant response names receipt ${r}, which the Goal response doesn't record for run ${stage.runId}`)
  }
  if (ev.phase !== "before_measurement" && bound.receiptIds.length === 0) out.push("Voice/assistant response names no receipt (receiptId)")
  const rendered =
    ev.voice?.answerKind === "task_state" ? stage.taskState
      : ev.voice?.answerKind === "execute_response" ? stage.executeResponse
        : stage.voiceOutcome
  if (!sameJson(rendered, voiceBody)) out.push("the Voice/assistant view isn't rendered from the captured response")
  return out
}

export type StageVerdict = { phase: M1Phase; verified: boolean; problems: string[] }

/**
 * Same-run evidence for a joined fixture: each required stage verified or not (with why), and the
 * fixture-wide problems: missing or repeated stages, a capture reused across stages, and the
 * wrong-scope refusals.
 */
export function m1EvidenceReport(fixture: M1Fixture): { stages: StageVerdict[]; problems: string[] } {
  const problems: string[] = []
  const stages: StageVerdict[] = M1_PHASES.map((phase) => {
    const matches = fixture.stages.filter((s) => s.evidence?.phase === phase)
    if (matches.length === 0) return { phase, verified: false, problems: ["unverified: no capture for this stage"] }
    if (matches.length > 1) return { phase, verified: false, problems: [`${matches.length} captures claim this stage`] }
    const p = stageEvidenceProblems(matches[0])
    return { phase, verified: p.length === 0, problems: p }
  })
  const runIds = new Set(fixture.stages.filter((s) => s.evidence).map((s) => s.runId))
  if (runIds.size > 1) problems.push(`evidence covers ${runIds.size} runs; one run is required`)
  const seen = new Map<string, string>()
  for (const s of fixture.stages) {
    for (const cap of [s.evidence?.goal, s.evidence?.voice]) {
      const id = text(cap?.context?.captureId)
      if (!id) continue
      const first = seen.get(id)
      if (first && first !== s.evidence!.phase) problems.push(`capture ${id} is used for both ${first} and ${s.evidence!.phase}`)
      else seen.set(id, s.evidence!.phase)
    }
  }
  const scope = fixture.stages.find((s) => s.evidence)?.scope
  const refusals = fixture.refusals ?? []
  if (!refusals.some((r) => r.case === "wrong_workspace")) problems.push("no wrong-workspace refusal captured")
  for (const r of refusals) {
    const c = r.capture
    if (![401, 403, 404].includes(c?.status)) problems.push(`${r.case}: expected a refusal, Core answered ${c?.status}`)
    if (scope && r.case === "wrong_workspace" && c?.context?.orgId === scope.orgId) problems.push("wrong_workspace: the request was sent in the right workspace")
    if (scope && r.case === "wrong_environment" && c?.context?.environment === scope.environment) problems.push("wrong_environment: the request was sent in the right environment")
  }
  return { stages, problems }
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
  if (fixture.provenance === "joined") {
    // "joined" is a claim; only the captured, scope-bound responses can back it.
    const report = m1EvidenceReport(fixture)
    for (const s of report.stages) for (const p of s.problems) out.push(`${s.phase}: ${p}`)
    out.push(...report.problems)
  }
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
