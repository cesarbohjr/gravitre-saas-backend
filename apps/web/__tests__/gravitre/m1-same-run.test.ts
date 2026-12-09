import { readFileSync } from "node:fs"
import { join } from "node:path"

import { describe, expect, it } from "vitest"

import { attributedValue, buildLedger } from "@/lib/goals/outcome-ledger"
import {
  m1EvidenceReport,
  m1OutcomeProof,
  m1FixtureViolations,
  type CaptureContext,
  type M1Fixture,
  type M1Phase,
  type M1Stage,
  type ScopedCapture,
  type VoiceAnswerKind,
} from "@/lib/m1-consumer-view"

/**
 * Goal bodies: Algo's execution-produced Goal capture (Pipecat runner, source 2691874d8), unchanged.
 * Capture contexts and Voice bodies below are FRONT-MADE (mock) to exercise the gate; they are not
 * evidence of a joined run. The real joined capture is still owed by Core/Algo.
 */
const dir = join(__dirname, "..", "fixtures", "m1-pipecat-2691874")
const goalHttp = JSON.parse(readFileSync(join(dir, "goal-http.json"), "utf8"))
const voiceDto = JSON.parse(readFileSync(join(dir, "voice-front-dto.json"), "utf8"))
const identity = JSON.parse(readFileSync(join(dir, "identity-comparison.json"), "utf8"))

const GOAL = identity.goalId as string
const RUN = identity.goalRunId as string
const METRIC = goalHttp.http.after.body.metricKey as string
const ORG = "org-goal"
const OTHER_ORG = "org-other"
const ENV = "e0000000-0000-4000-8000-000000000001"
const OTHER_ENV = "e0000000-0000-4000-8000-000000000002"
const scope = { orgId: ORG, environment: ENV }
const PHASE_MINUTE: Record<string, string> = { before_measurement: "10", after_attestation: "20", after_replay: "30" }

const ctx = (captureId: string, over: Partial<CaptureContext> = {}): CaptureContext => ({
  captureId, requestId: `req-${captureId}`, recordedBy: "test-capture-harness", transport: "http", timeZone: "UTC",
  authenticated: true, orgId: ORG, environment: ENV, method: "GET",
  path: `/api/goals/objectives/${GOAL}/progress`,
  capturedAt: `2026-12-08T22:${PHASE_MINUTE[captureId.replace(/^(goal|voice)-/, "")] ?? "40"}:00Z`, ...over,
})
const cap = <T,>(captureId: string, body: T, over: Partial<CaptureContext> = {}, status = 200): ScopedCapture<T> => ({ context: ctx(captureId, over), status, body })
const RECEIPT = buildLedger(goalHttp.http.after.body.linkedRecords)[0].effects[0].receiptId as string
/** Front-made Voice task state: names its run and Goal, and from attestation on the receipt it reports. */
const taskState = (stageName: string) => ({
  lifecycle_envelope: {
    run_id: RUN, customer_stage: stageName, objective_id: GOAL,
    ...(stageName === "before_measurement" ? {} : { receipt_id: RECEIPT }),
  },
})

const goalKey: Record<M1Phase, "before" | "after" | "replay"> = { before_measurement: "before", after_attestation: "after", after_replay: "replay" }

/** A stage rendered from, and backed by, its own captures. */
function stage(phase: M1Phase, voice: { id: string; kind?: VoiceAnswerKind; body?: Record<string, unknown>; over?: Partial<CaptureContext> } = { id: `voice-${phase}` }): M1Stage {
  const goalBody = goalHttp.http[goalKey[phase]].body
  const kind = voice.kind ?? "task_state"
  const body = voice.body ?? taskState(phase)
  return {
    label: phase, scope, runId: RUN, originatingGoalId: GOAL, metricKey: METRIC,
    goals: { [GOAL]: goalBody },
    taskState: kind === "task_state" ? body : null,
    executeResponse: kind === "execute_response" ? (body as never) : null,
    voiceOutcome: kind === "outcome_readout" ? body : null,
    evidence: {
      phase,
      goal: cap(`goal-${phase}`, goalBody, { capturedAt: `2026-12-08T22:${PHASE_MINUTE[phase]}:00Z` }),
      voice: { ...cap(voice.id, body, { path: "/api/assistant/conversation/c1", capturedAt: `2026-12-08T22:${PHASE_MINUTE[phase]}:30Z`, ...voice.over }), answerKind: kind },
    },
  }
}
const refusal = { case: "wrong_workspace" as const, capture: cap("refused-ws", goalHttp.http.wrongEnvironment.body, { orgId: OTHER_ORG }, 404) }
const joined = (stages: M1Stage[], refusals: M1Fixture["refusals"] = [refusal], timeZone: M1Fixture["timeZone"] = "UTC"): M1Fixture =>
  ({ provenance: "joined", source: "test", timeZone, stages, refusals })
const all = () => [stage("before_measurement"), stage("after_attestation"), stage("after_replay")]

describe("positive control: three distinct scope-bound captures of one run", () => {
  it("every stage is verified and nothing is violated", () => {
    const f = joined(all())
    expect(m1EvidenceReport(f).stages.map((s) => [s.phase, s.verified])).toEqual([
      ["before_measurement", true], ["after_attestation", true], ["after_replay", true],
    ])
    expect(m1FixtureViolations(f)).toEqual([])
  })
})

describe("false pass 1: a run id in task state alone doesn't prove the workspace", () => {
  it("task state naming the right run, captured in another workspace, is refused", () => {
    const s = [stage("before_measurement"), stage("after_attestation", { id: "v-wrong-ws", over: { orgId: OTHER_ORG } }), stage("after_replay")]
    expect(m1FixtureViolations(joined(s)).join("\n")).toMatch(/after_attestation: Voice\/assistant response: captured in workspace org-other, not org-goal/)
  })
  it("task state with no capture context at all doesn't count", () => {
    const s = all()
    s[1] = { ...s[1], evidence: { ...s[1].evidence!, voice: { ...s[1].evidence!.voice, context: undefined as never } } }
    expect(m1FixtureViolations(joined(s)).join("\n")).toMatch(/after_attestation: Voice\/assistant response: no capture context/)
  })
  it("a loose task state with no captures fails the stage instead of passing", () => {
    const s = all()
    s[0] = { ...s[0], evidence: null }
    expect(m1EvidenceReport(joined(s)).stages[0]).toEqual({ phase: "before_measurement", verified: false, problems: ["unverified: no capture for this stage"] })
  })
  it("wrong environment and unauthenticated captures are refused too", () => {
    const env = [stage("before_measurement"), stage("after_attestation", { id: "v-env", over: { environment: OTHER_ENV } }), stage("after_replay")]
    expect(m1FixtureViolations(joined(env)).join("\n")).toMatch(new RegExp(`captured in environment ${OTHER_ENV}, not ${ENV}`))
    const anon = [stage("before_measurement"), stage("after_attestation", { id: "v-anon", over: { authenticated: false } }), stage("after_replay")]
    expect(m1FixtureViolations(joined(anon)).join("\n")).toMatch(/not an authenticated request/)
  })
})

describe("false pass 2: one post-measurement answer doesn't stand for the whole run", () => {
  it("only the after-attestation stage has captures: before and after replay are reported unverified", () => {
    const s = [{ ...stage("before_measurement"), evidence: null }, stage("after_attestation"), { ...stage("after_replay"), evidence: null }]
    const r = m1EvidenceReport(joined(s))
    expect(r.stages.filter((x) => !x.verified).map((x) => x.phase)).toEqual(["before_measurement", "after_replay"])
    expect(m1FixtureViolations(joined(s)).join("\n")).toMatch(/before_measurement: unverified: no capture for this stage[\s\S]*after_replay: unverified/)
  })
  it("the same Voice capture copied into every stage is refused", () => {
    const s = [stage("before_measurement", { id: "v-one" }), stage("after_attestation", { id: "v-one" }), stage("after_replay", { id: "v-one" })]
    expect(m1FixtureViolations(joined(s)).join("\n")).toMatch(/capture v-one is used for both before_measurement and after_attestation/)
  })
  it("two captures claiming one stage, and a fixture of two runs, are refused", () => {
    const twice = [...all(), stage("after_replay", { id: "v-extra" })]
    expect(m1EvidenceReport(joined(twice)).stages[2].problems).toEqual(["2 captures claim this stage"])
  })
})

describe("conflicting identifiers and wrong-scope refusals", () => {
  it("the Voice answer for another run is refused (Algo's real Voice readout, BLOCKED_DIFFERENT_RUNS)", () => {
    const s = [stage("before_measurement"), stage("after_attestation", { id: "v-readout", kind: "outcome_readout", body: voiceDto.completed }), stage("after_replay")]
    const v = m1FixtureViolations(joined(s)).join("\n")
    expect(v).toMatch(new RegExp(`Voice/assistant response is for run ${voiceDto.completed.runId}, not ${RUN}`))
    expect(v).toMatch(/says workspace aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa, but was captured in org-goal/)
  })
  it("a readout relabelled with the Goal run but stating another workspace is refused", () => {
    const relabelled = { ...voiceDto.completed, runId: RUN }
    const s = [stage("before_measurement"), stage("after_attestation", { id: "v-relabel", kind: "outcome_readout", body: relabelled }), stage("after_replay")]
    expect(m1FixtureViolations(joined(s)).join("\n")).toMatch(/says workspace aaaaaaaa/)
  })
  it("a Goal response for another Goal, or a view not rendered from the capture, is refused", () => {
    const s = all()
    s[1] = { ...s[1], evidence: { ...s[1].evidence!, goal: cap("goal-wrong", goalHttp.http.wrongGoal.body) } }
    expect(m1FixtureViolations(joined(s)).join("\n")).toMatch(/Goal response is for 00000000-0000-0000-0000-000000000065/)
    const edited = all()
    edited[2] = { ...edited[2], goals: { [GOAL]: { ...goalHttp.http.replay.body, current: 2 } } }
    expect(m1FixtureViolations(joined(edited)).join("\n")).toMatch(/after_replay: the Goal view isn't rendered from the captured Goal response/)
  })
  it("a wrong-workspace request must be refused; a 200 there, or no refusal captured, fails", () => {
    expect(m1FixtureViolations(joined(all(), [{ ...refusal, capture: { ...refusal.capture, status: 200 } }])).join("\n")).toMatch(/wrong_workspace: expected a refusal, Core answered 200/)
    expect(m1FixtureViolations(joined(all(), [])).join("\n")).toMatch(/no wrong-workspace refusal captured/)
  })
})

describe("false pass 3: a Voice result is bound to the Goal and the receipt, not just the run", () => {
  const readout = (over: Record<string, unknown>) => ({ runId: RUN, objectiveId: GOAL, receiptId: RECEIPT, ...over })
  const at = (phase: M1Phase, body: Record<string, unknown>, kind: VoiceAnswerKind = "outcome_readout") =>
    M1_ORDER.map((p) => (p === phase ? stage(p, { id: `v-${phase}-bound`, kind, body }) : stage(p)))
  const M1_ORDER: M1Phase[] = ["before_measurement", "after_attestation", "after_replay"]
  it("positive control: a readout naming this run, Goal and receipt verifies", () => {
    const f = joined(at("after_attestation", readout({})))
    expect(m1EvidenceReport(f).stages.every((x) => x.verified)).toBe(true)
    expect(m1FixtureViolations(f)).toEqual([])
  })
  it("the right run reported against another Goal is refused", () => {
    expect(m1FixtureViolations(joined(at("after_attestation", readout({ objectiveId: "goal-other" })))).join("\n"))
      .toMatch(new RegExp(`after_attestation: Voice/assistant response is for Goal goal-other, not ${GOAL}`))
  })
  it("the right run and Goal with a receipt the Goal response doesn't record for this run is refused", () => {
    expect(m1FixtureViolations(joined(at("after_replay", readout({ receiptId: "receipt-other" })))).join("\n"))
      .toMatch(new RegExp(`after_replay: Voice/assistant response names receipt receipt-other, which the Goal response doesn't record for run ${RUN}`))
  })
  it("a result that names no Goal or no receipt after attestation is unverified, with the missing field named", () => {
    const { objectiveId: _g, ...noGoal } = readout({})
    expect(m1FixtureViolations(joined(at("after_attestation", noGoal))).join("\n")).toMatch(/after_attestation: Voice\/assistant response names no Goal \(objectiveId\)/)
    const { receiptId: _r, ...noReceipt } = readout({})
    expect(m1FixtureViolations(joined(at("after_replay", noReceipt))).join("\n")).toMatch(/after_replay: Voice\/assistant response names no receipt \(receiptId\)/)
  })
  it("a receipt claimed before measurement is refused", () => {
    expect(m1FixtureViolations(joined(at("before_measurement", readout({})))).join("\n"))
      .toMatch(/before_measurement: Voice\/assistant response names receipt .*, which the Goal response doesn't record/)
  })
  it("every accepted path is bound: task state and execute response with another Goal are refused", () => {
    const ts = { lifecycle_envelope: { run_id: RUN, objective_id: "goal-other", receipt_id: RECEIPT } }
    expect(m1FixtureViolations(joined(at("after_attestation", ts, "task_state"))).join("\n")).toMatch(/is for Goal goal-other/)
    const ex = { execution_result: { structured: { runId: RUN, objectiveId: GOAL, receiptId: "receipt-other" } } }
    expect(m1FixtureViolations(joined(at("after_attestation", ex, "execute_response"))).join("\n")).toMatch(/names receipt receipt-other/)
  })
  it("conflicting Goals inside one answer are refused", () => {
    const ex = { execution_result: { structured: { runId: RUN, objectiveId: GOAL, receiptId: RECEIPT } }, task_state: { lifecycle_envelope: { run_id: RUN, objective_id: "goal-other" } } }
    expect(m1FixtureViolations(joined(at("after_attestation", ex, "execute_response"))).join("\n")).toMatch(/is for Goal goal-other/)
  })
})

describe("Front reads Algo's Goal capture (Goal path only)", () => {
  it("unknown before measurement (not zero), one credit after, none on replay", () => {
    expect(attributedValue(goalHttp.http.before.body, METRIC)).toEqual({ state: "unknown" })
    expect(attributedValue(goalHttp.http.after.body, METRIC)).toEqual({ state: "measured", value: 1 })
    expect(attributedValue(goalHttp.http.replay.body, METRIC)).toEqual({ state: "measured", value: 1 })
  })
  it("three metrics and two outcomes on one receipt are one verified write, not several", () => {
    const body = goalHttp.http.after.body
    expect(Object.keys(body.attributedToObjective)).toHaveLength(3)
    const rows = buildLedger(body.linkedRecords)
    expect(rows.map((r) => [r.runId, r.kind])).toEqual([[RUN, "verified"]])
    expect(new Set(rows[0].effects.map((e) => e.receiptId)).size).toBe(1)
  })
  it("a cancelled run earns nothing and is shown as cancelled", () => {
    const body = goalHttp.cancelled.goalResponse.body
    expect(attributedValue(body, METRIC)).toEqual({ state: "unknown" })
    expect(buildLedger(body.linkedRecords).map((r) => r.kind)).toEqual(["cancelled"])
  })
})

describe("false pass 4: every stage is one Goal, workspace, environment, run and receipt, with provenance from the source", () => {
  const ORDER: M1Phase[] = ["before_measurement", "after_attestation", "after_replay"]
  const readout = (over: Record<string, unknown> = {}) => ({ runId: RUN, objectiveId: GOAL, receiptId: RECEIPT, environmentId: ENV, ...over })
  const withVoice = (phase: M1Phase, body: Record<string, unknown>, over: Partial<CaptureContext> = {}) =>
    ORDER.map((p) => (p === phase ? stage(p, { id: `v-${phase}-4`, kind: "outcome_readout", body, over }) : stage(p)))
  const ws = (frames: unknown[], closeCode: number | null, status?: number) => ({
    case: "wrong_workspace" as const,
    capture: {
      context: ctx("refused-voice-ws", { orgId: OTHER_ORG, transport: "websocket", method: "WS", path: "/api/voice/pipecat/ws" }),
      ...(status === undefined ? {} : { status }),
      body: null,
      websocket: { frames, closeCode },
    } as never,
  })
  const FORBIDDEN = { type: "error", error: "Not a member of the requested organization", error_class: "forbidden" }
  const wsVoice = (phase: M1Phase) => ({ transport: "websocket" as const, method: "WS", path: "/api/voice/pipecat/ws", capturedAt: `2026-12-08T22:${PHASE_MINUTE[phase]}:30Z` })

  it("the environment must be Core's environment UUID, not a name", () => {
    const named = all().map((s) => ({ ...s, scope: { ...s.scope, environment: "production" } }))
    expect(m1FixtureViolations(joined(named)).join("\n")).toMatch(/environment "production" is not an environment UUID/)
  })
  it("a Voice answer stating another environment is refused, even when captured in the right one", () => {
    expect(m1FixtureViolations(joined(withVoice("after_attestation", readout({ environmentId: OTHER_ENV })))).join("\n"))
      .toMatch(new RegExp(`after_attestation: Voice/assistant response says environment ${OTHER_ENV}, but was captured in ${ENV}`))
  })
  it("stages scoped to different workspaces, environments, runs or Goals are one fixture only if all agree", () => {
    const s = all()
    s[2] = { ...s[2], scope: { orgId: OTHER_ORG, environment: ENV } }
    s[2].evidence = { ...s[2].evidence!, goal: { ...s[2].evidence!.goal, context: { ...s[2].evidence!.goal.context, orgId: OTHER_ORG } }, voice: { ...s[2].evidence!.voice, context: { ...s[2].evidence!.voice.context, orgId: OTHER_ORG } } }
    expect(m1FixtureViolations(joined(s)).join("\n")).toMatch(/stages are scoped to 2 workspaces; one is required/)
    const g = all()
    g[0] = { ...g[0], originatingGoalId: "goal-other", goals: { "goal-other": g[0].goals[GOAL] } }
    expect(m1FixtureViolations(joined(g)).join("\n")).toMatch(/stages name 2 originating Goals; one is required/)
  })
  it("the receipt after replay must be the receipt after attestation", () => {
    const s = ORDER.map((p) =>
      p === "after_attestation" ? stage(p, { id: "v-a", kind: "outcome_readout", body: readout() })
        : p === "after_replay" ? stage(p, { id: "v-r", kind: "outcome_readout", body: readout({ receiptId: "receipt-new" }) })
          : stage(p))
    expect(m1FixtureViolations(joined(s)).join("\n")).toMatch(new RegExp(`after_replay: Voice/assistant names receipt receipt-new; after_attestation named ${RECEIPT}`))
  })
  it("request provenance must come from the source: request id and recorder, never blank", () => {
    expect(m1FixtureViolations(joined(withVoice("after_attestation", readout(), { requestId: "" }))).join("\n"))
      .toMatch(/after_attestation: Voice\/assistant response: no request id recorded at the source \(context\.requestId, producer: capturing harness\)/)
    expect(m1FixtureViolations(joined(withVoice("after_attestation", readout(), { recordedBy: "" }))).join("\n"))
      .toMatch(/no recorder named \(context\.recordedBy, producer: capturing harness\)/)
  })
  it("a reused request or capture is refused, also within one stage", () => {
    expect(m1FixtureViolations(joined(withVoice("after_replay", readout(), { requestId: "req-goal-after_replay" }))).join("\n"))
      .toMatch(/request req-goal-after_replay is captured twice/)
    const s = all()
    s[1] = { ...s[1], evidence: { ...s[1].evidence!, voice: { ...s[1].evidence!.voice, context: { ...s[1].evidence!.voice.context, captureId: "goal-after_attestation" } } } }
    expect(m1FixtureViolations(joined(s)).join("\n")).toMatch(/capture goal-after_attestation is used twice in after_attestation/)
  })
  it("stages out of time order are refused", () => {
    const s = all()
    s[2].evidence!.goal.context.capturedAt = "2026-12-08T22:05:00Z"
    expect(m1FixtureViolations(joined(s)).join("\n")).toMatch(/after_replay was captured before after_attestation/)
  })
  it("UTC and Vancouver runs stay separate: one clock per fixture", () => {
    const s = withVoice("after_attestation", readout(), { timeZone: "America/Vancouver", capturedAt: "2026-12-08T14:20:30-08:00" })
    expect(m1FixtureViolations(joined(s)).join("\n")).toMatch(/after_attestation: Voice\/assistant response: captured on the America\/Vancouver clock; this fixture is the UTC run/)
    const off = withVoice("after_attestation", readout(), { capturedAt: "2026-12-08T14:20:30-08:00" })
    expect(m1FixtureViolations(joined(off)).join("\n")).toMatch(/captured at 2026-12-08T14:20:30-08:00, which isn't a UTC time/)
    const van = all().map((st) => ({ ...st, evidence: { ...st.evidence!,
      goal: { ...st.evidence!.goal, context: { ...st.evidence!.goal.context, timeZone: "America/Vancouver", capturedAt: st.evidence!.goal.context.capturedAt.replace("T22:", "T14:").replace("Z", "-08:00") } },
      voice: { ...st.evidence!.voice, context: { ...st.evidence!.voice.context, timeZone: "America/Vancouver", capturedAt: st.evidence!.voice.context.capturedAt.replace("T22:", "T14:").replace("Z", "-08:00") } } } }))
    const vRef = { ...refusal, capture: { ...refusal.capture, context: { ...refusal.capture.context, timeZone: "America/Vancouver", capturedAt: "2026-12-08T14:45:00-08:00" } } }
    expect(m1FixtureViolations(joined(van, [vRef], "America/Vancouver"))).toEqual([])
  })
  it("the Voice wrong-workspace denial is the WebSocket's own answer: an error frame and close 1008", () => {
    const s = ORDER.map((p) => stage(p, { id: `v-ws-${p}`, over: wsVoice(p) }))
    expect(m1FixtureViolations(joined(s, [refusal])).join("\n")).toMatch(/no wrong-workspace refusal captured on the Voice WebSocket/)
    expect(m1FixtureViolations(joined(s, [refusal, ws([FORBIDDEN], 1008)]))).toEqual([])
  })
  it("an HTTP status on a WebSocket refusal is invented and refused; so are a missing close or error frame", () => {
    const s = ORDER.map((p) => stage(p, { id: `v-ws-${p}`, over: wsVoice(p) }))
    expect(m1FixtureViolations(joined(s, [refusal, ws([FORBIDDEN], 1008, 403)])).join("\n")).toMatch(/wrong_workspace: a WebSocket refusal has no HTTP status; 403 wasn't observed on the socket/)
    expect(m1FixtureViolations(joined(s, [refusal, ws([FORBIDDEN], null)])).join("\n")).toMatch(/wrong_workspace: the WebSocket wasn't closed with 1008/)
    expect(m1FixtureViolations(joined(s, [refusal, ws([{ type: "transcript", text: "hi" }], 1008)])).join("\n")).toMatch(/wrong_workspace: no error frame with error_class "forbidden" or "auth"/)
    expect(m1FixtureViolations(joined(s, [refusal, ws([FORBIDDEN, { type: "assistant_text", text: "Your ticket was rescued" }], 1008)])).join("\n")).toMatch(/wrong_workspace: the socket sent content after refusing/)
  })
  it("states what the captures prove: unknown before, one credit after attestation, none added on replay", () => {
    expect(m1OutcomeProof(joined(all()))).toEqual({
      before_measurement: { total: "unknown", proves: true },
      after_attestation: { total: "measured:1", credits: 1, proves: true },
      after_replay: { total: "measured:1", creditsAdded: 0, proves: true },
      problems: [],
    })
    const twice = all()
    twice[2] = { ...twice[2], goals: { [GOAL]: { ...goalHttp.http.replay.body, attributedToObjective: { ...goalHttp.http.replay.body.attributedToObjective, [METRIC]: 2 } } } }
    expect(m1OutcomeProof(joined(twice)).problems).toContain("after_replay: replay added 1 credit; none is allowed")
  })
  it("a missing Voice field is named with the endpoint that should produce it", () => {
    const s = ORDER.map((p) => stage(p, { id: `v-ts-${p}`, kind: "task_state", body: { lifecycle_envelope: { run_id: RUN } } }))
    const v = m1FixtureViolations(joined(s)).join("\n")
    expect(v).toMatch(/names no Goal \(objectiveId\); producer: Core conversation task_state\.lifecycle_envelope/)
    expect(v).toMatch(/names no receipt \(receiptId\); producer: Core conversation task_state\.lifecycle_envelope/)
  })
})

describe("consumer check: Algo's captures exactly as delivered (2691874d8), nothing added", () => {
  // Each stage pairs Core's Goal body with the only Voice body that exists, with no capture context
  // because none was recorded. Front writes no context, id or status into them.
  const asDelivered = (phase: M1Phase, voiceBody: Record<string, unknown>): M1Stage => ({
    label: phase, scope: { orgId: "", environment: "" }, runId: RUN, originatingGoalId: GOAL, metricKey: METRIC,
    goals: { [GOAL]: goalHttp.http[goalKey[phase]].body },
    voiceOutcome: voiceBody,
    evidence: {
      phase,
      goal: { status: goalHttp.http[goalKey[phase]].status, body: goalHttp.http[goalKey[phase]].body } as never,
      voice: { status: 200, body: voiceBody, answerKind: "outcome_readout" } as never,
    },
  })
  const delivered: M1Fixture = {
    provenance: "joined", source: identity.sourceSha, timeZone: undefined as never,
    stages: [asDelivered("before_measurement", voiceDto.pending), asDelivered("after_attestation", voiceDto.completed), asDelivered("after_replay", voiceDto.completed)],
    refusals: [{ case: "wrong_environment", capture: { status: goalHttp.http.wrongEnvironment.status, body: goalHttp.http.wrongEnvironment.body } as never }],
  }
  it("the Goal path proves unknown before, one credit after attestation and none added on replay", () => {
    expect(m1OutcomeProof(delivered)).toEqual({
      before_measurement: { total: "unknown", proves: true },
      after_attestation: { total: "measured:1", credits: 1, proves: true },
      after_replay: { total: "measured:1", creditsAdded: 0, proves: true },
      problems: [],
    })
  })
  it("the same-run gate stays closed, and each missing field is named", () => {
    const r = m1EvidenceReport(delivered)
    expect(r.stages.every((s) => !s.verified)).toBe(true)
    const all = [...r.stages.flatMap((s) => s.problems.map((p) => `${s.phase}: ${p}`)), ...r.problems].join("\n")
    expect(all).toMatch(/Goal response: no capture context/)
    expect(all).toMatch(/Voice\/assistant response: no capture context/)
    expect(all).toMatch(new RegExp(`Voice/assistant response is for run ${identity.voiceRunId}, not ${RUN}`))
    expect(all).toMatch(/names no Goal \(objectiveId\); producer: Core business-outcome readout/)
    expect(all).toMatch(/names no receipt \(receiptId\); producer: Core business-outcome readout/)
    expect(all).toMatch(/environment "" is not an environment UUID/)
    expect(all).toMatch(/fixture clock \(none\) is not UTC or America\/Vancouver/)
    expect(all).toMatch(/no wrong-workspace refusal captured/)
    expect(all).toMatch(/wrong_environment: no capture context/)
  })
})
