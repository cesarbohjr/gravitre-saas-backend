import { describe, expect, it } from "vitest"
import type { ObjectiveLinkedRun, ObjectiveProgress } from "@/lib/api"
import {
  attributedValue,
  buildLedger,
  countBy,
  currentShare,
  effectLabel,
  directionOf,
  filterLedger,
  ledgerNotes,
  nextAction,
  RUN_LABEL,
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
  it("a completed run without verified attribution is not a result", () => {
    // Proof read, no attested outcome.
    const [done] = buildLedger(records([run("a", { verifiedOutcomes: [] })]))
    expect([done.kind, done.proofUnknown, RUN_LABEL[done.kind]]).toEqual(["run_finished", false, "Run finished · no verified outcome"])
    // No proof record Core could read: unavailable evidence, not a failure and not a result.
    const [unread] = buildLedger(records([run("b")]))
    expect([unread.kind, unread.proofUnknown, RUN_LABEL[unread.kind]]).toEqual(["evidence_unavailable", true, "Evidence unavailable"])
  })
  it("a run with an attested success is verified, newest result first", () => {
    const [row] = buildLedger(records([run("a", { verifiedOutcomes: [effect("o1", "failure", "2026-12-01T00:00:00Z"), effect("o2", "success")] })]))
    expect(row.kind).toBe("verified")
    expect(row.effects.map((e) => e.outcomeId)).toEqual(["o2", "o1"])
  })
  it("a failed outcome without a metric delta is a verified failure, never 'no change' or zero", () => {
    const [row] = buildLedger(records([run("a", { verifiedOutcomes: [effect("o1", "failure")] })]))
    expect(row.kind).toBe("verified_failure")
    expect(RUN_LABEL[row.kind]).toBe("Verified · unsuccessful")
    expect(effectLabel(row.effects[0])).toBe("Verified · unsuccessful")
    expect(Object.values(RUN_LABEL).join(" ")).not.toMatch(/no change/i)
    // Core sends no measurement for it, so the total stays unknown rather than 0.
    expect(attributedValue({ attributedToObjective: {}, attributionStatus: "available" }, "meetings")).toEqual({ state: "unknown" })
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
    const rows = buildLedger(
      records([
        run("a", { verifiedOutcomes: [effect("o", "success")] }),
        run("b", { status: "failed" }),
        run("c", { status: "verifying" }),
        run("d", { verifiedOutcomes: [effect("o2", "failure")] }),
      ]),
    )
    expect(countBy(rows)).toEqual({ all: 4, verified: 2, waiting: 1, problems: 1 })
    expect(filterLedger(rows, "problems").map((r) => r.runId)).toEqual(["b"])
  })
})

describe("values are Core's totals, never a client sum", () => {
  const base = { attributedToObjective: { meetings: 4, revenue: 0 } }
  it("available: measured, including an explicit measured zero", () => {
    expect(attributedValue({ ...base, attributionStatus: "available" }, "meetings")).toEqual({ state: "measured", value: 4 })
    expect(attributedValue({ ...base, attributionStatus: "available" }, "revenue")).toEqual({ state: "measured", value: 0 })
  })
  it("partial: an incomplete signed total, positive or negative", () => {
    expect(attributedValue({ ...base, attributionStatus: "partial" }, "meetings")).toEqual({ state: "partial", value: 4 })
    expect(attributedValue({ attributedToObjective: { meetings: -2 }, attributionStatus: "partial" }, "meetings")).toEqual({ state: "partial", value: -2 })
  })
  it("signed adjustments can carry a total across zero; each read is Core's, never a running bound", () => {
    expect(attributedValue({ attributedToObjective: { m: 2 }, attributionStatus: "partial" }, "m")).toEqual({ state: "partial", value: 2 })
    expect(attributedValue({ attributedToObjective: { m: -1 }, attributionStatus: "partial" }, "m")).toEqual({ state: "partial", value: -1 })
    expect(attributedValue({ attributedToObjective: { m: -1 }, attributionStatus: "available" }, "m")).toEqual({ state: "measured", value: -1 })
  })
  it("truncated linked records make a total incomplete", () => {
    expect(attributedValue({ ...base, attributionStatus: "available", linkedRecords: records([], true) }, "meetings")).toEqual({ state: "partial", value: 4 })
    expect(attributedValue({ ...base, attributionStatus: "available", linkedRecords: records([], false) }, "meetings")).toEqual({ state: "measured", value: 4 })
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
    expect(notes.join(" ")).toMatch(/total from this goal's runs is incomplete/)
    expect(notes.join(" ")).toMatch(/raise or lower/)
    expect(notes.join(" ")).not.toMatch(/minimum|at least/i)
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
  it("one pending decision links to its request by the id the queue lists it under, never the decision record's", () => {
    const runs = buildLedger(records([run("a 1", { status: "pending_approval", approvals: [{ approvalId: "ap 1", status: "pending" }], viewerCanApprove: true })]))
    expect(nextAction({ progress: progress(), runs })).toMatchObject({ kind: "approve", href: "/approvals?id=a%201" })
    // Paused partway: the queue doesn't list it, so it opens on its own page.
    const partway = buildLedger(records([run("b", { status: "awaiting_approval", approvals: [{ approvalId: "ap 2", status: "pending" }], viewerCanApprove: true })]))
    expect(nextAction({ progress: progress(), runs: partway })).toMatchObject({ kind: "approve", href: "/runs/b" })
  })
  it.each([[false, "Waiting for an approver"], [undefined, "A decision is waiting"]] as const)(
    "a decision this person can't make, or may not be able to, is never called theirs (%s)", (viewerCanApprove, title) => {
      const runs = buildLedger(records([run("a", { approvals: [{ approvalId: "ap1", status: "pending" }], viewerCanApprove })]))
      const next = nextAction({ progress: progress(), runs })
      expect(next).toMatchObject({ kind: "approver", title, href: "/runs/a", cta: "View the run" })
      expect(JSON.stringify(next)).not.toMatch(/\byou\b/i)
    },
  )
  it.each([["pending_approval", "on the Approvals page"], ["awaiting_approval", "on the run's own page"]])(
    "someone who can't decide is told where it's decided (%s)", (status, where) => {
      const runs = buildLedger(records([run("a", { status, approvals: [{ approvalId: "ap1", status: "pending" }], viewerCanApprove: false })]))
      expect(nextAction({ progress: progress(), runs })?.detail).toContain(where)
    },
  )
  it("only the decisions this person can make are counted as theirs", () => {
    const pending = (id: string, viewerCanApprove: boolean) => run(id, { status: "pending_approval", approvals: [{ approvalId: `ap-${id}`, status: "pending" }], viewerCanApprove })
    const runs = buildLedger(records([pending("a", false), pending("b", true)]))
    expect(nextAction({ progress: progress(), runs })).toMatchObject({ kind: "approve", title: "1 decision is waiting on you", href: "/approvals?id=b" })
  })
  it("a request whose plan changed asks for it to be closed first, for either person", () => {
    for (const viewerCanApprove of [true, false]) {
      const runs = buildLedger(records([run("old", { status: "pending_approval", approvals: [{ approvalId: "ap1", status: "pending" }], viewerCanApprove, planChanged: true })]))
      expect(nextAction({ progress: progress(), runs })).toMatchObject({ title: "Close the older request first", href: "/runs/old", cta: "Open the older run" })
    }
  })
  it("a plain failure stops being the next step once a newer run exists; one that may have changed something doesn't", () => {
    const rejected = run("new", { status: "cancelled", approvalStatus: "rejected", approvals: [{ approvalId: "x", status: "rejected" }] })
    const next = (older: ObjectiveLinkedRun, newer = rejected) => nextAction({ progress: progress(), runs: buildLedger(records([newer, older])) })
    expect(next(run("f", { status: "failed" }))).toMatchObject({ title: "The change was rejected", href: "/runs/new" })
    const unsure = run("u", { status: "failed", playKey: "rescue", stopReason: { reason: "change_unconfirmed", message: "It may have been made." } })
    expect(next(unsure)).toMatchObject({ kind: "problem", detail: "It may have been made.", href: "/runs/u" })
    // A newer verified result of the same Play settles it. A different Play's, or one with no Play named, says nothing about it.
    const verified = (playKey?: string) => run("v", { playKey, verifiedOutcomes: [effect("o", "success")] } as never)
    expect(next(unsure, verified("rescue")).kind).not.toBe("problem")
    for (const other of ["remind", undefined]) expect(next(unsure, verified(other))).toMatchObject({ kind: "problem", href: "/runs/u" })
  })
  it("a failed run links to the run, with no retry offered", () => {
    const runs = buildLedger(records([run("a", { status: "failed" })]))
    expect(nextAction({ progress: progress(), runs })).toMatchObject({ kind: "problem", href: "/runs/a" })
  })
  it("define, reached, connect, wait, start", () => {
    // A goal without a target can still be started. "Set a target" had no control behind it, so it was a dead end.
    expect(nextAction({ progress: progress({ target: null }), runs: [] }).kind).toBe("start")
    expect(nextAction({ progress: progress({ remaining: 0, current: 40 }), runs: [] }).kind).toBe("reached")
    expect(nextAction({ progress: progress({ plan: [{ playKey: "p", name: "X", why: "", status: "blocked", movesPrimary: true }] }), runs: [] }).kind).toBe("connect")
    expect(nextAction({ progress: progress({ actionsAwaitingVerification: 2 }), runs: [] }).kind).toBe("wait")
    // Core 3974b89f: pending is per measurement, so a waiting action may already be partly credited.
    const wait = nextAction({ progress: progress({ actionsAwaitingVerification: 2 }), runs: [] })
    expect(wait).toMatchObject({ title: "2 actions are still being confirmed" })
    expect(wait.detail).toBe("Nothing to do yet. Each result counts once it's confirmed.")
    expect(nextAction({ progress: progress({ actionsAwaitingVerification: 1, measurementsAwaitingVerification: 5 }), runs: [] })).toMatchObject({
      title: "5 results are still being confirmed", detail: "Nothing to do yet. One change can have several results. Each counts once it's confirmed.",
    })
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

describe("approved run that stopped before any effect (directive 7656341688)", () => {
  const approved = { approvalStatus: "approved", approvals: [{ approvalId: "ap", status: "approved" as const }], verifiedOutcomes: [] }
  it("Core's partial_success is 'stopped partway', a problem, never running, finished or verified", () => {
    const [row] = buildLedger(records([run("m1", { ...approved, status: "partial_success" } as never)]))
    expect(row.kind).toBe("interrupted")
    expect(RUN_LABEL[row.kind]).toBe("Stopped partway · not retried")
    expect(filterLedger([row], "problems")).toHaveLength(1)
    expect(filterLedger([row], "waiting")).toHaveLength(0)
    expect(filterLedger([row], "verified")).toHaveLength(0)
    expect(nextAction({ progress: { target: 95, current: null, remaining: null, plan: [], actionsAwaitingVerification: 0 } as never, runs: [row] })).toMatchObject({ kind: "problem", title: "A run stopped partway" })
  })
  it("a failed approved run stays 'failed'; awaiting_approval waits on a decision", () => {
    expect(buildLedger(records([run("f", { ...approved, status: "failed" } as never)]))[0].kind).toBe("failed")
    const waiting = buildLedger(records([run("w", { status: "awaiting_approval", approvalStatus: null, approvals: [], verifiedOutcomes: [] } as never)]))[0]
    expect(waiting.kind).toBe("approval")
  })
})

describe("inconclusive, paused and flagged runs (directive 7656536360 items 1-3)", () => {
  const approved = { approvalStatus: "approved", approvals: [{ approvalId: "ap", status: "approved" as const }], verifiedOutcomes: [] }
  const row = (status: string) => buildLedger(records([run("x", { ...approved, status } as never)]))[0]
  const noTarget = { target: 95, current: null, remaining: null, plan: [], actionsAwaitingVerification: 0 } as never
  it("verification_inconclusive is a concluded check with no proof: a problem, not running or verified", () => {
    const r = row("verification_inconclusive")
    expect([r.kind, RUN_LABEL[r.kind]]).toEqual(["inconclusive", "Checked · no proof of a change"])
    expect(filterLedger([r], "problems")).toHaveLength(1)
    expect(filterLedger([r], "verified")).toHaveLength(0)
    expect(nextAction({ progress: noTarget, runs: [r] })).toMatchObject({ kind: "problem", title: "A check couldn't confirm a change" })
  })
  it("a run that stopped short shows Core's sentence as written, whatever its status", () => {
    const message = "The connected app didn't confirm the change."
    for (const status of ["verification_inconclusive", "failed", "flagged_for_review"]) {
      const [r] = buildLedger(records([run("x", { ...approved, status, stopReason: { reason: "change_unconfirmed", message } } as never)]))
      expect(nextAction({ progress: noTarget, runs: [r] })).toMatchObject({ kind: "problem", title: "Change not confirmed", detail: message, href: r.href })
    }
    const [away] = buildLedger(records([run("x", { ...approved, status: "failed", stopReason: { reason: "connector_unavailable", message: "Away." } } as never)]))
    expect(nextAction({ progress: noTarget, runs: [away] })).toMatchObject({ title: "Stopped, a connected app wasn't available", detail: "Away." })
    const [partly] = buildLedger(records([run("x", { ...approved, status: "partial_success", stopReason: { reason: "partly_done", message: "1 of 2 done." } } as never)]))
    expect(nextAction({ progress: noTarget, runs: [partly] })).toMatchObject({ kind: "problem", title: "A run stopped partway", detail: "1 of 2 done." })
    // A finished run has nothing to explain.
    expect(row("completed").stopReason).toBeNull()
  })
  it("paused is its own state: waiting, not failed, no next-step action", () => {
    const r = row("paused")
    expect([r.kind, RUN_LABEL[r.kind]]).toEqual(["paused", "Paused"])
    expect(filterLedger([r], "waiting")).toHaveLength(1)
    expect(filterLedger([r], "problems")).toHaveLength(0)
    expect(nextAction({ progress: noTarget, runs: [r] }).kind).not.toBe("problem")
  })
  it("asks for a ticket only when it's known that nothing has run yet", () => {
    const plan = [{ playKey: "p", name: "SLA Rescue", status: "ready", capabilityActions: { t: "freshservice.tickets.update_status" } }]
    const next = (status: string) => nextAction({ progress: { ...noTarget, plan, linkedRecords: { status, truncated: false, runs: [] } } as never, runs: [] }).title
    expect(next("available")).toBe("Choose the ticket to change")
    expect(next("unavailable")).toBe("Start the plan")
  })
  it("flagged_for_review is not a decision waiting on this person", () => {
    const r = row("flagged_for_review")
    expect([r.kind, RUN_LABEL[r.kind], r.pendingApprovalIds]).toEqual(["flagged", "Flagged for review", []])
    expect(nextAction({ progress: noTarget, runs: [r] })).toMatchObject({ kind: "problem", title: "A run is held for review", cta: "See the run" })
  })
})
