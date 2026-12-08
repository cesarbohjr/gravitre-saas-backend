import { describe, expect, it } from "vitest"
import type { ObjectiveLinkedRun } from "@/lib/api"
import { buildLedger, countBy, ledgerNotes } from "@/lib/goals/outcome-ledger"
import { runTrace } from "@/lib/goals/outcome-trace"
import { m1Violations, type M1Stage } from "@/lib/m1-consumer-view"

/**
 * A replayed response can carry the same receipt again: inside one run (the same outcome listed
 * twice) or on a second run Core linked to the goal. One receipt is one result. It is shown once,
 * counted once, and the repeat is said out loud rather than hidden.
 */
const ok = (outcomeId: string, receiptId: string, at = "2026-12-08T07:30:00Z") => ({ outcomeId, receiptId, verifiedAt: at, result: "success" as const })
const run = (runId: string, outcomes: ReturnType<typeof ok>[]): ObjectiveLinkedRun => ({
  runId,
  playRunId: `p_${runId}`,
  status: "completed",
  approvalStatus: "approved",
  approvals: [],
  approvalsTruncated: false,
  verifiedOutcomes: outcomes,
})
const records = (runs: ObjectiveLinkedRun[]) => ({ status: "available" as const, truncated: false, runs })

describe("the same receipt on replay counts once", () => {
  it("one run listing the same outcome twice shows one verified result", () => {
    const [row] = buildLedger(records([run("r1", [ok("o1", "rcpt_1"), ok("o1", "rcpt_1")])]))
    expect(row.effects).toHaveLength(1)
    expect(runTrace(row)[2].text).toBe("Confirmed by the source system")
  })

  it("two distinct outcomes in one run stay two", () => {
    const [row] = buildLedger(records([run("r1", [ok("o1", "rcpt_1"), ok("o2", "rcpt_2")])]))
    expect(row.effects).toHaveLength(2)
  })

  it("a receipt already shown on a newer run is marked on the older one and not counted again", () => {
    const rows = buildLedger(records([run("r2", [ok("o1", "rcpt_1")]), run("r1", [ok("o1", "rcpt_1")])]))
    expect(rows.map((r) => [r.runId, r.repeatedReceipt])).toEqual([
      ["r2", false],
      ["r1", true],
    ])
    expect(runTrace(rows[1])[2].text).toBe("Same receipt as a newer run listed here: one result, not two")
    expect(countBy(rows).verified).toBe(1)
    expect(ledgerNotes({ linkedRecords: records([]), attributionStatus: "available" }, rows)).toContain(
      "A receipt appears on more than one run. It's one result, and it's counted once here.",
    )
  })

  it("the M1 view shows a replayed run once, with no violation", () => {
    const stage: M1Stage = {
      label: "replay",
      scope: { orgId: "org", environment: "production" },
      runId: "r1",
      originatingGoalId: "g1",
      metricKey: "sla_met_pct",
      goals: {
        g1: {
          attributedToObjective: { sla_met_pct: 1 },
          attributionStatus: "available",
          linkedRecords: records([run("r1", [ok("o1", "rcpt_1"), ok("o1", "rcpt_1")])]),
        } as never,
      },
    }
    expect(m1Violations(stage)).toEqual([])
  })
})
