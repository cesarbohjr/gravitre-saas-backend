import { readFileSync } from "node:fs"
import { join } from "node:path"

import { describe, expect, it } from "vitest"

import { attributedValue, buildLedger } from "@/lib/goals/outcome-ledger"
import {
  m1EvidenceReport,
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
const scope = { orgId: ORG, environment: "production" }

const ctx = (captureId: string, over: Partial<CaptureContext> = {}): CaptureContext => ({
  captureId, authenticated: true, orgId: ORG, environment: "production", method: "GET",
  path: `/api/goals/objectives/${GOAL}/progress`, capturedAt: `2026-12-08T22:${captureId.length}0:00Z`, ...over,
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
      goal: cap(`goal-${phase}`, goalBody),
      voice: { ...cap(voice.id, body, { path: "/api/assistant/conversation/c1", ...voice.over }), answerKind: kind },
    },
  }
}
const refusal = { case: "wrong_workspace" as const, capture: cap("refused-ws", goalHttp.http.wrongEnvironment.body, { orgId: OTHER_ORG }, 404) }
const joined = (stages: M1Stage[], refusals = [refusal]): M1Fixture => ({ provenance: "joined", source: "test", stages, refusals })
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
    const env = [stage("before_measurement"), stage("after_attestation", { id: "v-env", over: { environment: "staging" } }), stage("after_replay")]
    expect(m1FixtureViolations(joined(env)).join("\n")).toMatch(/captured in environment staging, not production/)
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
