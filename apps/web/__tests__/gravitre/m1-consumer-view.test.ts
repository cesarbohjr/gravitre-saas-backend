import { readFileSync } from "node:fs"

import { describe, expect, it } from "vitest"

import { buildM1View, m1FixtureViolations, type M1Fixture, type M1Stage } from "@/lib/m1-consumer-view"

/**
 * MOCK evidence. This fixture is Front-made, shaped like Core's CR-3 progress response, the execute
 * answer and task_state.lifecycle_envelope. It is not execution-produced and proves nothing about
 * Core. The joined block at the end runs the same rules on Algo's fixture when M1_JOINED_FIXTURE
 * points at it, and is skipped otherwise.
 */
const RUN = "run_m1"
const GOAL = "goal_sla"
const OTHER = "goal_other"
const scope = { orgId: "org_a", environment: "production" }

const run = (over: Record<string, unknown> = {}) => ({
  runId: RUN,
  playRunId: "play_run_m1",
  status: "completed",
  approvalStatus: "approved",
  approvals: [{ approvalId: "apr_m1", status: "approved" as const }],
  approvalsTruncated: false,
  verifiedOutcomes: [] as { outcomeId: string; receiptId: string; verifiedAt: string; result: "success" | "failure" }[] | null,
  ...over,
})
const progress = (runs: unknown[], total: number | undefined, status: "available" | "partial" | "unavailable" = "available") => ({
  attributedToObjective: total === undefined ? {} : { sla_met: total },
  attributionStatus: status,
  linkedRecords: { status: "available" as const, runs: runs as never, truncated: false },
})
const otherGoal = progress([], 7)
const envelope = (customer_stage: string, execution_verified = false) => ({ lifecycle_envelope: { customer_stage, execution_verified } })
const receipt = { outcomeId: "out_m1", receiptId: "rcpt_m1", verifiedAt: "2026-12-08T10:00:00Z", result: "success" as const }

const beforeApproval: M1Stage = {
  label: "before approval",
  scope, runId: RUN, originatingGoalId: GOAL, metricKey: "sla_met",
  goals: { [GOAL]: progress([run({ status: "pending_approval", approvalStatus: "pending_approval", approvals: [{ approvalId: "apr_m1", status: "pending" }] })], 4), [OTHER]: otherGoal },
  pendingTask: { type: "update_ticket", status: "awaiting_confirm" } as never,
  taskState: envelope("needs_approval"),
}
const afterWrite: M1Stage = {
  label: "after write verification, before SLA measurement",
  scope, runId: RUN, originatingGoalId: GOAL, metricKey: "sla_met",
  goals: { [GOAL]: progress([run({ verifiedOutcomes: [receipt] })], 4), [OTHER]: otherGoal },
  executeResponse: { success: true, message: "Ticket updated.", execution_result: { success: true, body: "Ticket updated." } },
  taskState: envelope("verified", true),
}
const afterCredit: M1Stage = {
  ...afterWrite,
  label: "after independent SLA credit",
  goals: { [GOAL]: progress([run({ verifiedOutcomes: [receipt] })], 5), [OTHER]: otherGoal },
}
const withheld: M1Stage = {
  ...afterWrite,
  label: "measurement withheld",
  goals: { [GOAL]: progress([run({ verifiedOutcomes: [receipt] })], 4, "partial"), [OTHER]: otherGoal },
}
const mock: M1Fixture = { provenance: "mock", source: "front-made", timeZone: "UTC", stages: [beforeApproval, afterWrite, afterCredit] }

describe("M1 consumer view on a MOCK fixture", () => {
  it("before approval: Approve is offered, nothing is complete, the run waits in its own Goal", () => {
    const v = buildM1View(beforeApproval)
    expect(v.approveOffered).toBe(true)
    expect(v.assistantLabel).toBe("Needs approval")
    expect(v.announcesCompletion).toBe(false)
    expect(v.goalsWithRun).toEqual([GOAL])
    expect(v.goals.find((g) => g.goalId === GOAL)!.runRows).toEqual([{ kind: "approval", label: "Waiting on your approval" }])
  })

  it("after write verification but before SLA measurement: the write is complete, the Goal total hasn't moved", () => {
    const v = buildM1View(afterWrite)
    expect(v.approveOffered).toBe(false)
    expect(v.assistantLabel).toBe("Complete")
    expect(v.announcesCompletion).toBe(true)
    expect(v.goals.find((g) => g.goalId === GOAL)!.runRows[0].label).toBe("Verified success")
    expect(v.goals.find((g) => g.goalId === GOAL)!.total).toEqual({ state: "measured", value: 4 })
  })

  it("after independent SLA credit: the originating Goal's total moves once, no other Goal changes", () => {
    expect(buildM1View(afterCredit).goals.find((g) => g.goalId === GOAL)!.total).toEqual({ state: "measured", value: 5 })
    expect(buildM1View(afterCredit).goals.find((g) => g.goalId === OTHER)!.total).toEqual({ state: "measured", value: 7 })
    expect(m1FixtureViolations(mock)).toEqual([])
  })

  it("when measurement is withheld: the total is marked incomplete, never a new value or zero", () => {
    const v = buildM1View(withheld)
    expect(v.goals.find((g) => g.goalId === GOAL)!.total).toEqual({ state: "partial", value: 4 })
    expect(m1FixtureViolations({ ...mock, stages: [beforeApproval, afterWrite, withheld] })).toEqual([])
  })

  it("an accepted but unverified write is not announced and not called Complete", () => {
    const v = buildM1View({ ...afterWrite, taskState: envelope("accepted") })
    expect(v.announcesCompletion).toBe(false)
    expect(v.assistantLabel).toBe("Outcome unconfirmed")
  })
})

describe("M1 rules catch a wrong result (MOCK negative cases)", () => {
  it("a result credited to another Goal", () => {
    const leaked = { ...afterCredit, goals: { ...afterCredit.goals, [OTHER]: progress([], 8) } }
    expect(m1FixtureViolations({ ...mock, stages: [beforeApproval, afterWrite, leaked] }).join("\n")).toMatch(/not the originating Goal/)
  })
  it("the run listed in a second Goal", () => {
    const listed = { ...afterWrite, goals: { ...afterWrite.goals, [OTHER]: progress([run({ verifiedOutcomes: [receipt] })], 7) } }
    expect(m1FixtureViolations({ ...mock, stages: [listed] }).join("\n")).toMatch(/outside its originating Goal/)
  })
  it("the run listed twice in its Goal is shown once", () => {
    const twice = { ...afterWrite, goals: { ...afterWrite.goals, [GOAL]: progress([run({ verifiedOutcomes: [receipt] }), run({ verifiedOutcomes: [receipt] })], 4) } }
    expect(buildM1View(twice).goals.find((g) => g.goalId === GOAL)!.runRows).toHaveLength(1)
  })
  it("credit before the run is verified", () => {
    const early = { ...afterCredit, goals: { ...afterCredit.goals, [GOAL]: progress([run()], 5) } }
    expect(m1FixtureViolations({ ...mock, stages: [beforeApproval, early] }).join("\n")).toMatch(/before the run was verified/)
  })
  it("credit counted twice for one run", () => {
    const again = { ...afterCredit, label: "second credit", goals: { ...afterCredit.goals, [GOAL]: progress([run({ verifiedOutcomes: [receipt] })], 6) } }
    expect(m1FixtureViolations({ ...mock, stages: [afterWrite, afterCredit, again] }).join("\n")).toMatch(/credited 2 times/)
  })
})

const joinedPath = process.env.M1_JOINED_FIXTURE
describe.skipIf(!joinedPath)("M1 consumer view on Algo's JOINED execution-produced fixture", () => {
  it("holds every M1 rule on the same run's Core answers", () => {
    const fixture = JSON.parse(readFileSync(joinedPath!, "utf8")) as M1Fixture
    expect(fixture.provenance).toBe("joined")
    expect(new Set(fixture.stages.map((s) => s.runId)).size).toBe(1)
    expect(m1FixtureViolations(fixture)).toEqual([])
  })
})
