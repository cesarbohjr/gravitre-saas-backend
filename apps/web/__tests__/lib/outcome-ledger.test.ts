import { describe, expect, it } from "vitest"
import {
  buildLedger,
  countBy,
  directionOf,
  entryBadge,
  entryFromResult,
  filterLedger,
  ledgerComplete,
  nextAction,
  verifiedShare,
} from "@/lib/goals/outcome-ledger"

const result = (id: string, state: string, over: Record<string, unknown> = {}, objective = "obj_1") => ({
  id,
  created_at: "2026-12-05T10:00:00Z",
  measured_at: null,
  metadata: {
    objective_id: objective,
    play_key: "warm-followup",
    verification_state: state,
    outcome_type: "meeting_booked",
    metric_key: "meetings_booked",
    delta_value: 1,
    unit: "count",
    source_records: [{ system: "hubspot", record_type: "meeting", record_id: "m1" }],
    occurred_at: "2026-12-06T09:12:00Z",
    ...over,
  },
})
const names = { "warm-followup": "Follow up on warm replies" }

describe("an entry claims only what Core recorded", () => {
  it("a verified result shows its change and where it was re-read", () => {
    const e = entryFromResult(result("r1", "VERIFIED SUCCESS"), "obj_1", names)!
    expect(e).toMatchObject({ kind: "verified", title: "Meeting booked", detail: "Follow up on warm replies · Re-read in HubSpot", delta: 1, at: "2026-12-06T09:12:00Z" })
    expect(entryBadge(e)).toBe("Verified +1")
  })
  it("an actioned result is awaiting verification and carries no value", () => {
    const e = entryFromResult(result("r2", "ACTIONED"), "obj_1", names)!
    expect(e.kind).toBe("awaiting")
    expect(e.delta).toBeNull()
    expect(entryBadge(e)).toBe("Awaiting verification")
    expect(e.detail).toContain("Counted only once HubSpot confirms it")
  })
  it("a verified failure is verified, with no change claimed", () => {
    const e = entryFromResult(result("r3", "VERIFIED FAILURE"), "obj_1", names)!
    expect([e.kind, e.delta, entryBadge(e)]).toEqual(["no_change", null, "Verified · no change"])
  })
  it("a value with a currency but no unit is shown as money", () => {
    const e = entryFromResult(result("r4", "VERIFIED SUCCESS", { unit: undefined, currency: "USD", delta_value: 184000 }), "obj_1", names)!
    expect(entryBadge(e)).toBe("Verified +$184K")
  })
  it("with no goal given, keeps a Play's rows for every goal", () => {
    expect(entryFromResult(result("r5", "VERIFIED SUCCESS", {}, "obj_other"), null, names)?.id).toBe("r5")
    expect(entryFromResult(result("r5", "VERIFIED SUCCESS", {}, "obj_other"), "obj_1", names)).toBeNull()
  })
  it("ignores another goal's results, recommendations and rows without an id", () => {
    expect(entryFromResult(result("r4", "VERIFIED SUCCESS", {}, "obj_2"), "obj_1", names)).toBeNull()
    expect(entryFromResult(result("r5", "RECOMMENDED"), "obj_1", names)).toBeNull()
    expect(entryFromResult({ metadata: { objective_id: "obj_1", verification_state: "ACTIONED" } }, "obj_1", names)).toBeNull()
  })
})

describe("the ledger", () => {
  it("dedupes results across Plays, adds CR-3 runs, and sorts newest first", () => {
    const entries = buildLedger({
      objectiveId: "obj_1",
      results: [result("r1", "VERIFIED SUCCESS"), result("r1", "VERIFIED SUCCESS"), result("r2", "ACTIONED", { occurred_at: "2026-12-07T08:00:00Z" })],
      activity: {
        state: "available",
        runs: [
          { playRunId: "p1", playKey: "warm-followup", status: "completed", startedAt: "2026-12-04T08:00:00Z", finishedAt: "2026-12-04T08:05:00Z" },
          { playRunId: "p2", playKey: "warm-followup", status: "failed", startedAt: "2026-12-03T08:00:00Z", finishedAt: "2026-12-03T08:01:00Z" },
        ],
        approvals: [],
        outcomes: [],
      },
      playNames: names,
    })
    expect(entries.map((e) => e.kind)).toEqual(["awaiting", "verified", "run_finished", "failed"])
    expect(entryBadge(entries[2])).toBe("Run finished · not a result")
    expect(entryBadge(entries[3])).toBe("Failed · not retried")
    expect(countBy(entries)).toEqual({ all: 4, verified: 1, waiting: 1, problems: 1 })
    expect(filterLedger(entries, "problems").map((e) => e.id)).toEqual(["run:p2"])
  })
  it("adds CR-3 outcomes once, with only verified ones carrying a value", () => {
    const entries = buildLedger({
      objectiveId: "obj_1",
      results: [result("r1", "VERIFIED SUCCESS")],
      activity: {
        state: "available",
        runs: [{ playRunId: "p1", playKey: "warm-followup", status: "completed", startedAt: null, finishedAt: null }],
        approvals: [],
        outcomes: [
          { outcomeId: "r1", playRunId: "p1", verificationStatus: "verified", confidence: 0.9, value: 1, verifiedAt: null, sourceUrl: null },
          { outcomeId: "o2", playRunId: "p1", verificationStatus: "verified", confidence: 0.9, value: 2, verifiedAt: "2026-12-07T08:00:00Z", sourceUrl: "https://app.hubspot.com/x" },
          { outcomeId: "o3", playRunId: "p1", verificationStatus: "awaiting_verification", confidence: null, value: 99, verifiedAt: null, sourceUrl: null },
        ],
      },
      playNames: names,
    })
    expect(entries.filter((e) => e.id === "r1")).toHaveLength(1)
    const o2 = entries.find((e) => e.id === "o2")!
    expect([o2.kind, o2.delta, o2.sourceUrl, o2.detail]).toEqual(["verified", 2, "https://app.hubspot.com/x", "Follow up on warm replies · Re-read in the source system"])
    expect(entries.find((e) => e.id === "o3")).toMatchObject({ kind: "awaiting", delta: null })
  })
  it("without CR-3 activity, lists results only", () => {
    const entries = buildLedger({ objectiveId: "obj_1", results: [result("r1", "VERIFIED SUCCESS")], activity: { state: "unavailable" }, playNames: names })
    expect(entries).toHaveLength(1)
  })
  it("says when the listed results don't add up to Core's total", () => {
    const entries = buildLedger({ objectiveId: "obj_1", results: [result("r1", "VERIFIED SUCCESS")], activity: { state: "unavailable" }, playNames: names })
    expect(ledgerComplete(entries, { metricKey: "meetings_booked", attributedToObjective: { meetings_booked: 1 } })).toBe(true)
    expect(ledgerComplete(entries, { metricKey: "meetings_booked", attributedToObjective: { meetings_booked: 11 } })).toBe(false)
    expect(ledgerComplete([], { metricKey: "meetings_booked", attributedToObjective: {} })).toBe(true)
  })
})

describe("progress is drawn only when its direction is known", () => {
  it("reads direction from Core's own remaining", () => {
    expect(directionOf({ target: 34, current: 19, remaining: 15 })).toBe("increase")
    expect(directionOf({ target: 5, current: 9, remaining: 4 })).toBe("decrease")
    expect(directionOf({ target: 5, current: 9, remaining: null })).toBeNull()
    expect(directionOf({ target: 5, current: 3, remaining: 0 })).toBe("decrease")
  })
  it("draws a share only for an increase, or a reached target", () => {
    expect(verifiedShare({ target: 34, current: 17, remaining: 17 })).toBe(0.5)
    expect(verifiedShare({ target: 5, current: 9, remaining: 4 })).toBeNull()
    expect(verifiedShare({ target: 5, current: 5, remaining: 0 })).toBe(1)
    expect(verifiedShare({ target: null, current: 5, remaining: null })).toBeNull()
  })
})

describe("the next action", () => {
  const plan = [{ playKey: "warm-followup", name: "Follow up on warm replies", why: "", status: "ready", movesPrimary: true }]
  const progress = { target: 34, current: 19, remaining: 15, plan, actionsAwaitingVerification: 0 }
  it("puts a waiting decision first", () => {
    const a = nextAction({ progress, entries: [], activity: { state: "available", runs: [], approvals: [{ id: "a1", title: null }], outcomes: [] } })
    expect(a).toMatchObject({ kind: "approve", title: "1 decision is waiting on you", href: "/approvals" })
  })
  it("then a failed run, never retried for you", () => {
    const entries = buildLedger({
      objectiveId: "obj_1",
      results: [],
      activity: { state: "available", runs: [{ playRunId: "p2", playKey: "warm-followup", status: "failed", startedAt: null, finishedAt: null }], approvals: [], outcomes: [] },
      playNames: names,
    })
    expect(nextAction({ progress, entries, activity: { state: "unavailable" } }).kind).toBe("problem")
  })
  it("asks for connections when every step is blocked, and waits honestly on verification", () => {
    expect(nextAction({ progress: { ...progress, plan: [{ ...plan[0], status: "blocked" }] }, entries: [], activity: { state: "unavailable" } })).toMatchObject({ kind: "connect", href: "/connectors" })
    expect(nextAction({ progress: { ...progress, actionsAwaitingVerification: 3 }, entries: [], activity: { state: "unavailable" } }).title).toBe("3 actions are waiting to be verified")
    expect(nextAction({ progress, entries: [], activity: { state: "unavailable" } }).kind).toBe("start")
    expect(nextAction({ progress: { ...progress, remaining: 0, current: 34 }, entries: [], activity: { state: "unavailable" } }).kind).toBe("reached")
    expect(nextAction({ progress: { ...progress, target: null }, entries: [], activity: { state: "unavailable" } }).kind).toBe("define")
  })
})

describe("when an entry happened", () => {
  const now = new Date(2026, 11, 7, 15, 0)
  it("reads as today, yesterday or a date, and never guesses a missing time", async () => {
    const { whenLabel } = await import("@/lib/goals/outcome-ledger")
    expect(whenLabel(new Date(2026, 11, 7, 9, 12).toISOString(), now)).toBe("Today 09:12")
    expect(whenLabel(new Date(2026, 11, 6, 23, 0).toISOString(), now)).toBe("Yesterday")
    expect(whenLabel(new Date(2026, 10, 3, 8, 0).toISOString(), now)).toBe("Nov 3")
    expect(whenLabel(new Date(2025, 10, 3, 8, 0).toISOString(), now)).toBe("Nov 3, 2025")
    expect(whenLabel(null, now)).toBe("Time not recorded")
    expect(whenLabel("nope", now)).toBe("Time not recorded")
  })
})
