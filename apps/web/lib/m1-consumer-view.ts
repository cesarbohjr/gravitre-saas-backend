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
 *
 * All stages are one Goal, one workspace, one environment (Core's environment UUID), one run and,
 * from attestation on, one receipt. Each capture carries the request id and the recorder that
 * captured it at the source. A fixture is one clock: the UTC and Vancouver runs are separate
 * fixtures. A Voice refusal over the WebSocket is evidenced by what the socket sent (its error
 * frame and close code), never by an HTTP status.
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
  /** The id the capturing harness put on the request it sent (provenance at the source). */
  requestId: string
  /** The harness that recorded this capture. */
  recordedBy: string
  transport: "http" | "websocket"
  timeZone: M1TimeZone
  authenticated: boolean
  orgId: string
  environment: string
  method: string
  path: string
  capturedAt: string
}

export type ScopedCapture<T = unknown> = { context: CaptureContext; status: number; body: T }

/** The two clocks Algo's runs use. A fixture is one of them; the runs are never mixed. */
export const M1_TIME_ZONES = ["UTC", "America/Vancouver"] as const
export type M1TimeZone = (typeof M1_TIME_ZONES)[number]

/** What a WebSocket actually sent: its frames, in order, and the close code (null if it never closed). */
export type WebSocketCapture = { frames: unknown[]; closeCode: number | null }

/** A refusal: over HTTP it has Core's status; over the WebSocket it has the socket's frames and close. */
export type RefusalCapture = {
  context: CaptureContext
  status?: number
  body?: unknown
  websocket?: WebSocketCapture
}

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
  capture: RefusalCapture
}

export type M1Fixture = {
  /** "mock" for Front-made fixtures; "joined" only for Algo's execution-produced fixture. */
  provenance: "mock" | "joined"
  source: string
  /** The clock this run was captured on. UTC and Vancouver runs are separate fixtures. */
  timeZone: M1TimeZone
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

/** Environment ids a Voice answer states, from the same places as its run id. */
function voiceEnvironmentIds(kind: VoiceAnswerKind, body: Record<string, unknown>): string[] {
  const ids = new Set<string>()
  const read = (o: Record<string, unknown> | null | undefined) => {
    if (!o) return
    for (const k of ["environmentId", "environment_id"]) { const t = text(o[k]); if (t) ids.add(t) }
  }
  if (kind === "execute_response") {
    const result = rec(body.execution_result)
    read(rec(result?.structured))
    for (const a of Array.isArray(result?.artifacts) ? result.artifacts : []) read(rec(rec(a)?.metadata))
    read(rec(rec(body.task_state)?.lifecycle_envelope))
  } else if (kind === "task_state") read(rec(body.lifecycle_envelope))
  else read(body)
  return [...ids]
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** Who should put a Voice field on the answer, named in every missing-field report. */
export const VOICE_FIELD_PRODUCER: Record<VoiceAnswerKind, string> = {
  task_state: "Core conversation task_state.lifecycle_envelope",
  execute_response: "Core POST /api/assistant/conversation/{id}/execute (execution_result.structured, artifacts[].metadata or task_state.lifecycle_envelope)",
  outcome_readout: "Core business-outcome readout presented by the assistant and Voice",
}

/** A capture time must be written on the fixture's clock: Z/+00:00 for UTC, -08:00/-07:00 for Vancouver. */
function onClock(at: string, zone: M1TimeZone): boolean {
  return zone === "UTC" ? /(Z|\+00:00)$/.test(at) : /-0[78]:00$/.test(at)
}

function clockProblems(label: string, c: CaptureContext | undefined, zone: M1TimeZone | undefined): string[] {
  if (!c || !zone) return []
  const out: string[] = []
  if (c.timeZone !== zone) out.push(`${label}: captured on the ${c.timeZone || "(no)"} clock; this fixture is the ${zone} run`)
  else if (!text(c.capturedAt) || !onClock(c.capturedAt, zone) || Number.isNaN(Date.parse(c.capturedAt)))
    out.push(`${label}: captured at ${c.capturedAt || "(no time)"}, which isn't a ${zone === "UTC" ? "UTC" : "Vancouver"} time`)
  return out
}

function provenanceProblems(label: string, c: CaptureContext): string[] {
  const out: string[] = []
  if (!text(c.requestId)) out.push(`${label}: no request id recorded at the source (context.requestId, producer: capturing harness)`)
  if (!text(c.recordedBy)) out.push(`${label}: no recorder named (context.recordedBy, producer: capturing harness)`)
  if (c.transport !== "http" && c.transport !== "websocket") out.push(`${label}: transport not recorded (context.transport, producer: capturing harness)`)
  return out
}

function contextProblems(label: string, capture: ScopedCapture<unknown> | null | undefined, scope: M1Stage["scope"]): string[] {
  if (!capture?.context) return [`${label}: no capture context, so it can't show which workspace it came from`]
  const c = capture.context
  const out: string[] = []
  if (!text(c.captureId)) out.push(`${label}: capture has no id`)
  out.push(...provenanceProblems(label, c))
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
  if (!UUID.test(stage.scope.environment ?? "")) out.push(`environment "${stage.scope.environment}" is not an environment UUID`)
  const gid = text(ev.goal?.context?.captureId)
  if (gid && gid === text(ev.voice?.context?.captureId)) out.push(`capture ${gid} is used twice in ${ev.phase}`)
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
  for (const env of voiceEnvironmentIds(ev.voice?.answerKind, voiceBody)) {
    if (ev.voice?.context && env !== ev.voice.context.environment) out.push(`Voice/assistant response says environment ${env}, but was captured in ${ev.voice.context.environment}`)
  }
  const producer = VOICE_FIELD_PRODUCER[ev.voice?.answerKind] ?? "(unknown answer kind)"
  const bound = voiceAnswerBindings(ev.voice?.answerKind, voiceBody)
  if (bound.goalIds.length === 0) out.push(`Voice/assistant response names no Goal (objectiveId); producer: ${producer}`)
  for (const g of bound.goalIds) if (g !== stage.originatingGoalId) out.push(`Voice/assistant response is for Goal ${g}, not ${stage.originatingGoalId}`)
  const runReceipts = new Set(
    buildLedger(goalBody.linkedRecords as never).filter((r) => r.runId === stage.runId).flatMap((r) => r.effects.map((e) => e.receiptId)),
  )
  for (const r of bound.receiptIds) {
    if (!runReceipts.has(r)) out.push(`Voice/assistant response names receipt ${r}, which the Goal response doesn't record for run ${stage.runId}`)
  }
  if (ev.phase !== "before_measurement" && bound.receiptIds.length === 0) out.push(`Voice/assistant response names no receipt (receiptId); producer: ${producer}`)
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
  const zone = fixture.timeZone
  if (!M1_TIME_ZONES.includes(zone)) problems.push(`fixture clock ${zone || "(none)"} is not UTC or America/Vancouver`)
  const stages: StageVerdict[] = M1_PHASES.map((phase) => {
    const matches = fixture.stages.filter((s) => s.evidence?.phase === phase)
    if (matches.length === 0) return { phase, verified: false, problems: ["unverified: no capture for this stage"] }
    if (matches.length > 1) return { phase, verified: false, problems: [`${matches.length} captures claim this stage`] }
    const ev = matches[0].evidence!
    const p = [
      ...stageEvidenceProblems(matches[0]),
      ...clockProblems("Goal response", ev.goal?.context, zone),
      ...clockProblems("Voice/assistant response", ev.voice?.context, zone),
    ]
    return { phase, verified: p.length === 0, problems: p }
  })
  const withEvidence = fixture.stages.filter((s) => s.evidence)
  const distinct = (f: (s: M1Stage) => string) => new Set(withEvidence.map(f)).size
  if (distinct((s) => s.runId) > 1) problems.push(`evidence covers ${distinct((s) => s.runId)} runs; one run is required`)
  if (distinct((s) => s.originatingGoalId) > 1) problems.push(`stages name ${distinct((s) => s.originatingGoalId)} originating Goals; one is required`)
  if (distinct((s) => s.scope.orgId) > 1) problems.push(`stages are scoped to ${distinct((s) => s.scope.orgId)} workspaces; one is required`)
  if (distinct((s) => s.scope.environment) > 1) problems.push(`stages are scoped to ${distinct((s) => s.scope.environment)} environments; one is required`)
  const seen = new Map<string, string>()
  const requests = new Map<string, string>()
  for (const s of fixture.stages) {
    for (const cap of [s.evidence?.goal, s.evidence?.voice]) {
      const id = text(cap?.context?.captureId)
      if (id) {
        const first = seen.get(id)
        if (first && first !== s.evidence!.phase) problems.push(`capture ${id} is used for both ${first} and ${s.evidence!.phase}`)
        else seen.set(id, s.evidence!.phase)
      }
      const req = text(cap?.context?.requestId)
      if (req) {
        if (requests.has(req)) problems.push(`request ${req} is captured twice (${requests.get(req)} and ${s.evidence!.phase})`)
        else requests.set(req, s.evidence!.phase)
      }
    }
  }
  // Stages happen in order: every capture of a stage comes after every capture of the stage before.
  const at = (phase: M1Phase, f: (xs: number[]) => number) => {
    const ev = fixture.stages.find((s) => s.evidence?.phase === phase)?.evidence
    const times = [ev?.goal?.context?.capturedAt, ev?.voice?.context?.capturedAt].map((x) => Date.parse(x ?? "")).filter((n) => !Number.isNaN(n))
    return times.length ? f(times) : null
  }
  for (let i = 1; i < M1_PHASES.length; i++) {
    const prevLast = at(M1_PHASES[i - 1], (xs) => Math.max(...xs))
    const first = at(M1_PHASES[i], (xs) => Math.min(...xs))
    if (prevLast !== null && first !== null && first <= prevLast) problems.push(`${M1_PHASES[i]} was captured before ${M1_PHASES[i - 1]} finished`)
  }
  // One receipt from attestation on: replay names the same receipt, never a new one.
  const receiptsAt = (phase: M1Phase) => {
    const ev = fixture.stages.find((s) => s.evidence?.phase === phase)?.evidence
    return ev ? voiceAnswerBindings(ev.voice?.answerKind, rec(ev.voice?.body) ?? {}).receiptIds : []
  }
  const attested = receiptsAt("after_attestation")
  for (const r of receiptsAt("after_replay")) {
    if (attested.length && !attested.includes(r)) problems.push(`after_replay: Voice/assistant names receipt ${r}; after_attestation named ${attested.join(", ")}`)
  }
  const scope = withEvidence[0]?.scope
  const voiceTransport = withEvidence.find((s) => s.evidence?.voice?.context?.transport === "websocket") ? "websocket" : "http"
  const refusals = fixture.refusals ?? []
  if (!refusals.some((r) => r.case === "wrong_workspace")) problems.push("no wrong-workspace refusal captured")
  else if (voiceTransport === "websocket" && !refusals.some((r) => r.case === "wrong_workspace" && r.capture?.context?.transport === "websocket"))
    problems.push("no wrong-workspace refusal captured on the Voice WebSocket")
  for (const r of refusals) {
    const c = r.capture
    if (!c?.context) { problems.push(`${r.case}: no capture context`); continue }
    problems.push(...provenanceProblems(r.case, c.context))
    problems.push(...clockProblems(r.case, c.context, zone))
    if (c.context.authenticated !== true) problems.push(`${r.case}: not an authenticated request, so it doesn't test the workspace check`)
    if (c.context.transport === "websocket") problems.push(...webSocketRefusalProblems(r.case, c))
    else if (![401, 403, 404].includes(c.status as number)) problems.push(`${r.case}: expected a refusal, Core answered ${c.status}`)
    if (scope && r.case === "wrong_workspace" && c.context.orgId === scope.orgId) problems.push("wrong_workspace: the request was sent in the right workspace")
    if (scope && r.case === "wrong_environment" && c.context.environment === scope.environment) problems.push("wrong_environment: the request was sent in the right environment")
  }
  return { stages, problems }
}

/** Close code Core's Voice WebSocket uses to refuse a session it won't serve (policy violation). */
export const VOICE_WS_REFUSAL_CLOSE = 1008
const REFUSAL_ERROR_CLASSES = new Set(["forbidden", "auth"])

/**
 * A WebSocket refusal is what the socket sent: an error frame with a refusal class, then close 1008,
 * and nothing after the refusal. The upgrade succeeded, so an HTTP status here would be invented.
 */
function webSocketRefusalProblems(label: string, c: RefusalCapture): string[] {
  const out: string[] = []
  if (typeof c.status === "number") out.push(`${label}: a WebSocket refusal has no HTTP status; ${c.status} wasn't observed on the socket`)
  const ws = c.websocket
  if (!ws) return [...out, `${label}: no WebSocket frames or close recorded (websocket.frames, websocket.closeCode; producer: capturing harness)`]
  if (ws.closeCode !== VOICE_WS_REFUSAL_CLOSE) out.push(`${label}: the WebSocket wasn't closed with ${VOICE_WS_REFUSAL_CLOSE} (closed with ${ws.closeCode ?? "nothing"})`)
  const frames = Array.isArray(ws.frames) ? ws.frames.map(rec) : []
  const idx = frames.findIndex((f) => f?.type === "error" && REFUSAL_ERROR_CLASSES.has(String(f?.error_class)))
  if (idx < 0) out.push(`${label}: no error frame with error_class "forbidden" or "auth"`)
  else if (frames.length > idx + 1) out.push(`${label}: the socket sent content after refusing`)
  return out
}

export type OutcomeProof = {
  before_measurement?: { total: string; proves: boolean }
  after_attestation?: { total: string; credits: number; proves: boolean }
  after_replay?: { total: string; creditsAdded: number; proves: boolean }
  problems: string[]
}

/**
 * What the Goal captures prove for the originating Goal, read with the screens' own functions:
 * unknown (not zero) before measurement, exactly one credit after attestation, none added on replay.
 */
export function m1OutcomeProof(fixture: M1Fixture): OutcomeProof {
  const problems: string[] = []
  const out: OutcomeProof = { problems }
  const totalAt = (phase: M1Phase) => {
    const s = fixture.stages.find((x) => x.evidence?.phase === phase)
    const body = s?.goals[s.originatingGoalId]
    return s && body ? attributedValue(body, s.metricKey) : null
  }
  const num = (v: AttributedValue | null) => (v && v.state === "measured" ? v.value : null)
  const before = totalAt("before_measurement")
  if (!before) problems.push("before_measurement: no Goal capture")
  else {
    const proves = before.state === "unknown"
    out.before_measurement = { total: totalKey(before), proves }
    if (!proves) problems.push(`before_measurement: total is ${totalKey(before)}; unknown is required before measurement`)
  }
  const after = totalAt("after_attestation")
  if (!after) problems.push("after_attestation: no Goal capture")
  else {
    const credits = num(after) ?? 0
    const proves = after.state === "measured" && credits === 1
    out.after_attestation = { total: totalKey(after), credits, proves }
    if (!proves) problems.push(`after_attestation: ${credits} credit(s); exactly one is required`)
  }
  const replay = totalAt("after_replay")
  if (!replay) problems.push("after_replay: no Goal capture")
  else {
    const creditsAdded = (num(replay) ?? 0) - (num(after) ?? 0)
    const proves = replay.state === "measured" && creditsAdded === 0
    out.after_replay = { total: totalKey(replay), creditsAdded, proves }
    if (!proves) problems.push(`after_replay: replay added ${creditsAdded} credit${creditsAdded === 1 ? "" : "s"}; none is allowed`)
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
