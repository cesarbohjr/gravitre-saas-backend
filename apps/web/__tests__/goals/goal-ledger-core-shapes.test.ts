import { describe, expect, it } from "vitest"
import type { ObjectiveLinkedRun, ObjectiveProgress } from "@/lib/api"
import { attributedValue, buildLedger, countBy, ledgerNotes, nextAction, RUN_LABEL } from "@/lib/goals/outcome-ledger"

/**
 * LOCAL FIXTURE, not Codex's joined proof. Shapes copy what Core writes today
 * (032591ae: backend/app/services/objective_execution_scope.py and routers/workflows.py):
 * - a rejected decision cancels the run: status "cancelled", approval_status "rejected";
 * - CR-3 lists approvals only as approved | rejected | pending, at most 50 per run;
 * - verifiedOutcomes is null when no durable proof could be read;
 * - attributedToObjective holds only core_measurement_attested deltas.
 * No route, field, receipt or successful result is invented here.
 */
const run = (id: string, over: Partial<ObjectiveLinkedRun> = {}): ObjectiveLinkedRun => ({
  runId: id,
  playRunId: `play_${id}`,
  status: "completed",
  approvalStatus: "not_required",
  approvals: [],
  approvalsTruncated: false,
  verifiedOutcomes: [],
  ...over,
})
const available = (runs: ObjectiveLinkedRun[], truncated = false) => ({ status: "available" as const, runs, truncated })
const progress = (over: Partial<ObjectiveProgress>): ObjectiveProgress =>
  ({
    target: 95,
    current: 90,
    remaining: 5,
    plan: [],
    actionsAwaitingVerification: 0,
    attributedToObjective: {},
    attributionStatus: "unavailable",
    linkedRecords: available([]),
    ...over,
  }) as ObjectiveProgress

describe("Goal → Play → approval → run ledger on Core's real shapes", () => {
  it("shows a rejected decision as declined, not cancelled", () => {
    const [row] = buildLedger(
      available([run("r1", { status: "cancelled", approvalStatus: "rejected", approvals: [{ approvalId: "ap1", status: "rejected" }] })]),
    )
    expect(row.kind).toBe("declined")
    expect(RUN_LABEL[row.kind]).toBe("Declined")
  })

  it("uses the run's own approval status when the rejected decision is beyond the listed 50", () => {
    const [row] = buildLedger(
      available([run("r2", { status: "cancelled", approvalStatus: "rejected", approvals: [], approvalsTruncated: true })]),
    )
    expect(row.kind).toBe("declined")
  })

  it("keeps a run waiting on an unlisted decision in Waiting, with no invented approval link", () => {
    const runs = buildLedger(
      available([run("r3", { status: "pending", approvalStatus: "pending_approval", approvals: [], approvalsTruncated: true, verifiedOutcomes: null })]),
    )
    expect(runs[0].kind).toBe("approval")
    expect(runs[0].pendingApprovalIds).toEqual([])
    expect(countBy(runs).waiting).toBe(1)
    // Only a listed id gets a "Review decision" link.
    expect(nextAction({ progress: progress({ linkedRecords: available([]) }), runs }).kind).not.toBe("approve")
  })

  it("a plain cancellation (no rejection) stays cancelled", () => {
    expect(buildLedger(available([run("c1", { status: "cancelled", approvalStatus: "approved" })]))[0].kind).toBe("cancelled")
  })

  it("a completed run or a verified ticket action moves no number until Core measures it", () => {
    const linked = available([
      run("done", { status: "completed", verifiedOutcomes: [] }),
      run("ticket", {
        status: "completed",
        verifiedOutcomes: [{ outcomeId: "o1", receiptId: "rcpt1", verifiedAt: "2026-12-08T09:00:00Z", result: "success" }],
      }),
    ])
    const runs = buildLedger(linked)
    expect(runs.map((r) => r.kind)).toEqual(["run_finished", "verified"])
    // Receipt present, but no attested measurement yet: Core reports nothing for the metric.
    const p = progress({ linkedRecords: linked, attributedToObjective: {}, attributionStatus: "partial" })
    expect(attributedValue(p, "sla_met_pct")).toEqual({ state: "unknown" })
  })

  it("keeps measured zero, unknown and signed incomplete totals apart", () => {
    const linked = available([run("a")])
    expect(attributedValue(progress({ linkedRecords: linked, attributedToObjective: { sla_met_pct: 0 }, attributionStatus: "available" }), "sla_met_pct")).toEqual({ state: "measured", value: 0 })
    expect(attributedValue(progress({ linkedRecords: linked, attributedToObjective: {}, attributionStatus: "available" }), "sla_met_pct")).toEqual({ state: "unknown" })
    expect(attributedValue(progress({ linkedRecords: linked, attributedToObjective: { sla_met_pct: -2 }, attributionStatus: "partial" }), "sla_met_pct")).toEqual({ state: "partial", value: -2 })
    expect(ledgerNotes(progress({ linkedRecords: linked, attributionStatus: "partial" }), buildLedger(linked)).join(" ")).toMatch(/raise or lower/)
  })

  it("a replayed request shows Core's one original run once", () => {
    const original = run("orig", { status: "running", approvalStatus: "approved", verifiedOutcomes: null })
    const rows = buildLedger(available([original, { ...original }]))
    expect(rows).toHaveLength(1)
    expect(rows[0].runId).toBe("orig")
  })

  it("an uncertain (unreadable) proof is unknown, never a failure or a result", () => {
    const [row] = buildLedger(available([run("u", { status: "completed", verifiedOutcomes: null })]))
    expect(row.kind).toBe("evidence_unavailable")
    expect(row.proofUnknown).toBe(true)
  })
})

describe("one receipt is one write in the trace (LOCAL FIXTURE)", () => {
  it("names one write and its outcomes when a receipt carries several", async () => {
    const { runTrace: buildTrace } = await import("@/lib/goals/outcome-trace")
    const effects = ["sla_met_pct", "tickets_triaged"].map((outcomeId) => ({ outcomeId, receiptId: "rc1", verifiedAt: "2026-12-08T10:00:00Z", result: "success" as const }))
    const [row] = buildLedger(available([run("r1", { verifiedOutcomes: effects })]))
    const step = buildTrace(row).find((s) => s.key === "confirmed")!
    expect(step.text).toBe("Confirmed by the source system: one write, 2 outcomes on its receipt")
    const [two] = buildLedger(available([run("r2", { verifiedOutcomes: [effects[0], { ...effects[1], receiptId: "rc2" }] })]))
    expect(buildTrace(two).find((s) => s.key === "confirmed")!.text).toBe("Confirmed by the source system, 2 results")
  })
})
