import { describe, expect, it } from "vitest"
import { closedLine, measurementStatus, pendingLine } from "@/lib/goals/measurement-status"
import { nextAction } from "@/lib/goals/outcome-ledger"

// Core's consumer example (907b6b3c1, docs/delivery/goal-progress-read-contract.md): one Freshservice action, five measurements.
const partial = { actionsAwaitingVerification: 1, measurementsAwaitingVerification: 1, measurementsClosedWithoutCredit: 0 }
const terminal = { actionsAwaitingVerification: 0, measurementsAwaitingVerification: 0, measurementsClosedWithoutCredit: 2 }
const full = { actionsAwaitingVerification: 0, measurementsAwaitingVerification: 0, measurementsClosedWithoutCredit: 0 }
const older = { actionsAwaitingVerification: 1 }

describe("Goal measurement states (Core 3974b89fe)", () => {
  it("partial: one measurement still being confirmed, one action, nothing closed", () => {
    const s = measurementStatus(partial)
    expect(pendingLine(s)).toBe("1 measurement still being confirmed")
    expect(closedLine(s)).toBeNull()
  })
  it("terminal no-credit: final, never 'still being confirmed'", () => {
    const s = measurementStatus(terminal)
    expect(pendingLine(s)).toBeNull()
    expect(closedLine(s)).toBe("2 measurements closed without credit")
  })
  it("fully credited: neither pending nor closed", () => {
    const s = measurementStatus(full)
    expect([pendingLine(s), closedLine(s)]).toEqual([null, null])
  })
  it("an older response stays readable per action and closed-without-credit is unknown, not zero", () => {
    const s = measurementStatus(older)
    expect(s).toEqual({ pendingUnit: "action", pending: 1, closedWithoutCredit: null })
    expect(pendingLine(s)).toBe("1 action still being confirmed")
    expect(closedLine(s)).toBeNull()
  })
  it("the two counts are never added together", () => {
    const s = measurementStatus({ actionsAwaitingVerification: 1, measurementsAwaitingVerification: 2, measurementsClosedWithoutCredit: 3 })
    expect(pendingLine(s)).toBe("2 measurements still being confirmed")
    expect(closedLine(s)).toBe("3 measurements closed without credit")
    expect(`${pendingLine(s)} ${closedLine(s)}`).not.toMatch(/\b5\b/)
  })
  it("ignores malformed counts", () => {
    expect(measurementStatus({ actionsAwaitingVerification: 1, measurementsAwaitingVerification: -1 as never })).toMatchObject({ pendingUnit: "action", pending: 1 })
  })
  it("next action: waits on pending measurements; closed without credit alone is not a wait", () => {
    const base = { target: 40, current: 10, remaining: 30, plan: [{ playKey: "p", name: "Follow up", why: "", status: "ready", movesPrimary: true }] }
    expect(nextAction({ progress: { ...base, ...partial }, runs: [] })).toMatchObject({ kind: "wait", title: "1 measurement is still being confirmed" })
    expect(nextAction({ progress: { ...base, ...terminal }, runs: [] }).kind).toBe("start")
    expect(nextAction({ progress: { ...base, ...full }, runs: [] }).kind).toBe("start")
    expect(nextAction({ progress: { ...base, actionsAwaitingVerification: 2 }, runs: [] })).toMatchObject({ kind: "wait", title: "2 actions are still being confirmed" })
  })
})
