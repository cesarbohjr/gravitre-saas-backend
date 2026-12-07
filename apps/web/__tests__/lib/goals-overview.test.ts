import { describe, expect, it } from "vitest"
import type { ObjectiveProgress } from "@/lib/api"
import type { GoalRecord } from "@/lib/goals-list"
import { isMeasured, overviewStats, pendingApprovals, rowNext, type ProgressRead } from "@/lib/goals/goals-overview"

const goal = (id: string, over: Partial<GoalRecord> = {}): GoalRecord => ({ id, objective: `Goal ${id}`, status: "active", ...over })
const measured = (id: string, over: Partial<GoalRecord> = {}) => goal(id, { category: "objective", successMetrics: { contract: { metricKey: "meetings_booked", target: { value: 34 } } }, ...over })
const progress = (over: Partial<ObjectiveProgress> = {}): ObjectiveProgress => ({
  objectiveId: "g",
  statement: "s",
  status: "active",
  metricKey: "meetings_booked",
  target: 34,
  period: "month",
  current: 19,
  currentStatus: "verified",
  remaining: 15,
  metrics: [],
  attributedToObjective: { meetings_booked: 3 },
  actionsAwaitingVerification: 4,
  plan: [{ playKey: "p", name: "P", why: "", status: "ready", movesPrimary: true }],
  planHistory: [],
  truthRule: "",
  ...over,
})
const loaded = (p: ObjectiveProgress): ProgressRead => ({ state: "loaded", progress: p })

describe("goals overview counts", () => {
  it("adds only like with like, and never zeroes what it couldn't read", () => {
    const goals = [measured("a"), measured("b"), measured("c"), goal("d"), goal("e", { status: "cancelled" }), measured("f", { status: "completed" })]
    const stats = overviewStats(goals, {
      a: loaded(progress()),
      b: loaded(progress({ attributedToObjective: {}, actionsAwaitingVerification: 1 })),
      c: { state: "failed" },
    })
    expect(stats).toEqual({ measured: 3, movedByVerified: 1, awaiting: 5, needANumber: 1, unread: 1 })
  })
  it("is unknown, not zero, while nothing has loaded", () => {
    expect(overviewStats([measured("a")], {})).toMatchObject({ movedByVerified: null, awaiting: null })
    expect(overviewStats([goal("d")], {})).toMatchObject({ measured: 0, movedByVerified: 0, awaiting: 0, needANumber: 1 })
  })
  it("treats a Goal as measured only when Core can count it", () => {
    expect(isMeasured(goal("x"))).toBe(false)
    expect(isMeasured(goal("x", { category: "objective" }))).toBe(true)
    expect(isMeasured(goal("x", { successMetrics: { contract: { metricKey: "k" } } }))).toBe(true)
  })
})

describe("one next step per row", () => {
  it("finishes setup for drafts and asks unmeasured goals for a measure", () => {
    expect(rowNext(goal("d", { status: "draft" }), undefined)).toMatchObject({ kind: "continue", label: expect.stringMatching(/^Finish setup · \d of \d$/) })
    expect(rowNext(goal("d"), undefined)).toEqual({ kind: "measure", label: "Add a measure" })
  })
  it("follows Core's state for measured goals", () => {
    expect(rowNext(measured("a"), loaded(progress()))).toEqual({ kind: "link", label: "Waiting on verification", href: "/goals/a#ledger" })
    expect(rowNext(measured("a"), loaded(progress({ actionsAwaitingVerification: 0 })))).toEqual({ kind: "link", label: "Start the plan", href: "/goals/a#plan" })
    expect(rowNext(measured("a"), loaded(progress({ plan: [{ playKey: "p", name: "P", why: "", status: "blocked", movesPrimary: true }] })))).toMatchObject({ href: "/connectors" })
    expect(rowNext(measured("a"), { state: "failed" })).toEqual({ kind: "link", label: "Open goal", href: "/goals/a" })
    expect(rowNext(measured("a", { status: "completed" }), undefined)).toEqual({ kind: "link", label: "See what was verified", href: "/goals/a" })
  })
})

describe("pending approvals", () => {
  it("reads either shape, keeps pending ones, newest first", () => {
    const list = pendingApprovals({
      approvals: [
        { id: "a1", title: "Old", status: "pending", requestedAt: "2026-12-01T00:00:00Z" },
        { id: "a2", title: "New", status: "pending", requestedAt: "2026-12-07T00:00:00Z" },
        { id: "a3", title: "Done", status: "approved" },
        { title: "No id" },
      ],
    })
    expect(list?.map((a) => a.id)).toEqual(["a2", "a1"])
    expect(pendingApprovals([{ id: "x" }])?.[0].title).toBe("A decision is waiting")
    expect(pendingApprovals(undefined)).toBeNull()
  })
})
