import { describe, expect, it } from "vitest"
import type { ObjectiveLinkedRun, ObjectiveProgress } from "@/lib/api"
import {
  attributedValue,
  buildLedger,
  countBy,
  currentShare,
  directionOf,
  filterLedger,
  ledgerNotes,
  nextAction,
} from "@/lib/goals/outcome-ledger"

const run = (id: string, over: Partial<ObjectiveLinkedRun> = {}): ObjectiveLinkedRun => ({
  runId: id,
  playRunId: `p_${id}`,
  status: "completed",
  approvalStatus: null,
  approvals: [],
  approvalsTruncated: false,
  verifiedOutcomes: null,
  ...over,
})
const effect = (id: string, result: "success" | "failure", at = "2026-12-06T09:00:00Z") => ({ outcomeId: id, receiptId: `r_${id}`, verifiedAt: at, result })
const records = (runs: ObjectiveLinkedRun[], truncated = false) => ({ status: "available" as const, runs, truncated })

describe("ledger rows come only from Core's linked runs", () => {
  it("a finished run with no attested result is not a result", () => {
    const [row] = buildLedger(records([run("a")]))
    expect(row.kind).toBe("run_finished")
    expect(row.proofUnknown).toBe(true)
  })
  it("a run with attested results is verified, newest result first", () => {
    const [row] = buildLedger(records([run("a", { verifiedOutcomes: [effect("o1", "failure", "2026-12-01T00:00:00Z"), effect("o2", "success")] })]))
    expect(row.kind).toBe("verified")
    expect(row.effects.map((e) => e.outcomeId)).toEqual(["o2", "o1"])
  })
  it("a pending decision outranks everything else on the run", () => {
    const [row] = buildLedger(records([run("a", { status: "running", approvals: [{ approvalId: "ap1", status: "pending" }] })]))
    expect([row.kind, row.pendingApprovalIds]).toEqual(["approval", ["ap1"]])
  })
  it("maps Core run states without inventing an outcome", () => {
    const kinds = buildLedger(
      records([
        run("v", { status: "verifying" }),
        run("f", { status: "failed" }),
        run("c", { status: "cancelled" }),
        run("d", { status: "completed", approvals: [{ approvalId: "x", status: "rejected" }] }),
        run("r", { status: "running" }),
      ]),
    ).map((r) => r.kind)
    expect(kinds).toEqual(["awaiting", "failed", "cancelled", "declined", "in_progress"])
  })
  it("keeps Core's order, drops duplicates, and shows nothing when records are unavailable", () => {
    expect(buildLedger(records([run("b"), run("a"), run("b")])).map((r) => r.runId)).toEqual(["b", "a"])
    expect(buildLedger({ status: "unavailable", runs: [run("a")], truncated: false })).toEqual([])
    expect(buildLedger(undefined)).toEqual([])
  })
  it("filters and counts", () => {
    const rows = buildLedger(records([run("a", { verifiedOutcomes: [effect("o", "success")] }), run("b", { status: "failed" }), run("c", { status: "verifying" })]))
    expect(countBy(rows)).toEqual({ all: 3, verified: 1, waiting: 1, problems: 1 })
    expect(filterLedger(rows, "problems").map((r) => r.runId)).toEqual(["b"])
  })
})

describe("values are Core's totals, never a client sum", () => {
  const base = { attributedToObjective: { meetings: 4, revenue: 0 } }
  it("available: measured, including an explicit measured zero", () => {
    expect(attributedValue({ ...base, attributionStatus: "available" }, "meetings")).toEqual({ state: "measured", value: 4 })
    expect(attributedValue({ ...base, attributionStatus: "available" }, "revenue")).toEqual({ state: "measured", value: 0 })
  })
  it("partial: a floor, not a complete total", () => {
    expect(attributedValue({ ...base, attributionStatus: "partial" }, "meetings")).toEqual({ state: "partial", value: 4 })
  })
  it("a missing metric, an unavailable status or an older Core is unknown, not zero", () => {
    expect(attributedValue({ ...base, attributionStatus: "available" }, "pipeline")).toEqual({ state: "unknown" })
    expect(attributedValue({ ...base, attributionStatus: "unavailable" }, "meetings")).toEqual({ state: "unknown" })
    expect(attributedValue(base, "meetings")).toEqual({ state: "unknown" })
  })
})

describe("the ledger says what it can't show", () => {
  it("truncation, clipped decisions and partial attribution each get a note", () => {
    const linked = records([run("a", { approvalsTruncated: true })], true)
    const notes = ledgerNotes({ linkedRecords: linked, attributionStatus: "partial" }, buildLedger(linked))
    expect(notes.join(" ")).toMatch(/newest 50 runs/)
    expect(notes.join(" ")).toMatch(/more decisions than are listed/)
    expect(notes.join(" ")).toMatch(/minimum/)
  })
  it("unavailable records never read as 'nothing happened'", () => {
    expect(ledgerNotes({ linkedRecords: undefined }, [])[0]).toMatch(/Nothing here means nothing happened/)
  })
  it("a complete record has no notes", () => {
    const linked = records([run("a")])
    expect(ledgerNotes({ linkedRecords: linked, attributionStatus: "available" }, buildLedger(linked))).toEqual([])
  })
})

describe("next step", () => {
  const progress = (over: Partial<ObjectiveProgress> = {}) =>
    ({ target: 40, current: 10, remaining: 30, plan: [{ playKey: "p", name: "Follow up", why: "", status: "ready", movesPrimary: true }], actionsAwaitingVerification: 0, ...over }) as ObjectiveProgress
  it("one pending decision links to that approval by Core's id", () => {
    const runs = buildLedger(records([run("a", { approvals: [{ approvalId: "ap 1", status: "pending" }] })]))
    expect(nextAction({ progress: progress(), runs })).toMatchObject({ kind: "approve", href: "/approvals?id=ap%201" })
  })
  it("a failed run links to the run, with no retry offered", () => {
    const runs = buildLedger(records([run("a", { status: "failed" })]))
    expect(nextAction({ progress: progress(), runs })).toMatchObject({ kind: "problem", href: "/runs/a" })
  })
  it("define, reached, connect, wait, start", () => {
    expect(nextAction({ progress: progress({ target: null }), runs: [] }).kind).toBe("define")
    expect(nextAction({ progress: progress({ remaining: 0, current: 40 }), runs: [] }).kind).toBe("reached")
    expect(nextAction({ progress: progress({ plan: [{ playKey: "p", name: "X", why: "", status: "blocked", movesPrimary: true }] }), runs: [] }).kind).toBe("connect")
    expect(nextAction({ progress: progress({ actionsAwaitingVerification: 2 }), runs: [] }).kind).toBe("wait")
    expect(nextAction({ progress: progress(), runs: [] }).kind).toBe("start")
  })
})

describe("direction", () => {
  it("reads direction from Core's remaining and draws a bar only for increase", () => {
    expect(directionOf({ target: 40, current: 10, remaining: 30 })).toBe("increase")
    expect(directionOf({ target: 5, current: 9, remaining: 4 })).toBe("decrease")
    expect(currentShare({ target: 40, current: 10, remaining: 30 })).toBe(0.25)
    expect(currentShare({ target: 5, current: 9, remaining: 4 })).toBeNull()
  })
})
