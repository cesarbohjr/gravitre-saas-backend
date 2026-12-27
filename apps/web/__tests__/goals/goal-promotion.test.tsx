// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ObjectiveProgress, ObjectiveResolution } from "@/lib/api"
import type { GoalRecord } from "@/lib/goals-list"

const mocks = vi.hoisted(() => ({ resolve: vi.fn(), promote: vi.fn() }))
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>()
  return { ...actual, objectivesApi: { ...actual.objectivesApi, resolve: mocks.resolve, promote: mocks.promote } }
})
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

import { ApiRequestError } from "@/lib/api"
import { GoalPromotionDialog } from "@/components/goals/goal-promotion-dialog"
import { previewMatches, promotionRequest, readPreview } from "@/lib/goals/goal-promotion"
import { canPromote, lifecycleAllowed, overviewStats, rowNext, type ProgressRead } from "@/lib/goals/goals-overview"

const SCOPE = { orgId: "org-a", environment: "production" }
const draft: GoalRecord = { id: "g1", objective: "Book more qualified meetings", status: "draft", updatedAt: "2026-12-01T10:00:00+00:00" }

function preview(over: { target?: Record<string, unknown>; metricKey?: string } = {}): ObjectiveResolution {
  return {
    status: "preview",
    objectiveId: null,
    legacyGoalId: "g1",
    brief: {
      contract: {
        metricKey: over.metricKey ?? "meetings_booked",
        metricLabel: "Meetings booked",
        unit: "count",
        target: over.target ?? { value: 30, relative: false, period: "month" },
        alternatives: [{ metricKey: "qualified_leads", label: "Qualified leads", score: 1 }],
      },
      plan: { steps: [{ playKey: "meeting_follow_up", name: "Meeting follow-up" }] },
      summary: "Book 30 meetings in the last 30 days.",
    },
  }
}

describe("CR-1 helpers", () => {
  it("reads Core's preview without guessing", () => {
    const ready = readPreview(preview())
    expect(ready).toMatchObject({ kind: "ready", metricKey: "meetings_booked", target: 30, period: "month", steps: ["Meeting follow-up"] })
    // A relative target ("20% more") isn't absolute: Core needs the number.
    expect(readPreview(preview({ target: { value: 24, requested: 20, relative: true, period: "quarter" } }))).toMatchObject({ target: null, relative: true, period: "quarter" })
    expect(readPreview({ status: "resolved", objectiveId: "g1" })).toEqual({ kind: "resolved" })
    expect(readPreview({ status: "clarification_required", objectiveId: null, legacyGoalId: "g1", summary: "Provide a business objective." })).toMatchObject({ kind: "clarify", question: "Provide a business objective." })
  })

  it("confirms only what was previewed", () => {
    const p = readPreview(preview())
    expect(previewMatches(p, { metricKey: "meetings_booked", target: 30, period: "month" })).toBe(true)
    expect(previewMatches(p, { metricKey: "meetings_booked", target: 31, period: "month" })).toBe(false)
    expect(previewMatches(p, { metricKey: "qualified_leads", target: 30, period: "month" })).toBe(false)
  })

  it("sends a timezone-aware reviewed time and refuses without one", () => {
    expect(promotionRequest("2026-12-01T10:00:00", { metricKey: "m", target: 1, period: "week" })?.expectedUpdatedAt).toBe("2026-12-01T10:00:00Z")
    expect(promotionRequest("2026-12-01T10:00:00+00:00", { metricKey: "m", target: 1, period: "week" })?.expectedUpdatedAt).toBe("2026-12-01T10:00:00+00:00")
    expect(promotionRequest(undefined, { metricKey: "m", target: 1, period: "week" })).toBeNull()
    expect(promotionRequest("2026-12-01T10:00:00Z", { metricKey: "m", target: null, period: "week" })).toBeNull()
  })

  it("offers promotion only for legacy drafts Core accepts, and no lifecycle for measured goals", () => {
    expect(canPromote(draft)).toBe(true)
    expect(canPromote({ ...draft, status: "active" })).toBe(false)
    expect(canPromote({ ...draft, category: "objective" })).toBe(false)
    expect(canPromote({ ...draft, objective: "ab" })).toBe(false)
    expect(canPromote({ ...draft, updatedAt: undefined })).toBe(false)
    expect(lifecycleAllowed({ ...draft, category: "objective" })).toBe(false)
    expect(lifecycleAllowed(draft)).toBe(true)
    expect(rowNext(draft, undefined, { canPromote: true })).toEqual({ kind: "promote", label: "Make it measurable" })
    expect(rowNext(draft, undefined, { canPromote: false }).kind).toBe("continue")
  })
})

describe("overview counts", () => {
  const progress = (over: Partial<ObjectiveProgress>): ObjectiveProgress =>
    ({ metricKey: "m", attributedToObjective: { m: 2 }, attributionStatus: "available", actionsAwaitingVerification: 1, plan: [], linkedRecords: { status: "available", runs: [], truncated: false }, ...over }) as ObjectiveProgress
  const goal = (id: string): GoalRecord => ({ id, objective: id, status: "active", category: "objective" })

  it("leaves unknown totals out instead of counting them as zero", () => {
    const reads: Record<string, ProgressRead> = {
      a: { state: "loaded", progress: progress({}) },
      b: { state: "loaded", progress: progress({ attributionStatus: "unavailable" }) },
      c: { state: "failed" },
      d: { state: "loaded", progress: progress({ attributedToObjective: { m: 0 } }) },
    }
    expect(overviewStats(["a", "b", "c", "d"].map(goal), reads)).toEqual({ measured: 4, movedByVerified: 1, awaiting: 3, needANumber: 0, unknown: 2 })
  })

  it("never counts an incomplete signed total as moved", () => {
    const reads: Record<string, ProgressRead> = {
      a: { state: "loaded", progress: progress({ attributionStatus: "partial", attributedToObjective: { m: 3 } }) },
      b: { state: "loaded", progress: progress({ attributionStatus: "partial", attributedToObjective: { m: -2 } }) },
      c: { state: "loaded", progress: progress({ attributedToObjective: { m: 0 } }) },
    }
    expect(overviewStats(["a", "b", "c"].map(goal), reads)).toMatchObject({ movedByVerified: 0, unknown: 2 })
  })

  it("shows nothing rather than zero before any progress is read", () => {
    expect(overviewStats([goal("a")], {})).toMatchObject({ movedByVerified: null, awaiting: null })
  })

  it("points a measured goal with a pending decision at that decision", () => {
    const read: ProgressRead = {
      state: "loaded",
      progress: progress({
        target: 10,
        linkedRecords: { status: "available", truncated: false, runs: [{ runId: "r1", playRunId: "p1", status: "awaiting_approval", approvalStatus: "pending", approvals: [{ approvalId: "ap1", status: "pending" }], viewerCanApprove: true, approvalsTruncated: false, verifiedOutcomes: [] }] },
      }),
    }
    expect(rowNext(goal("a"), read)).toEqual({ kind: "link", label: "Review decision", href: "/approvals?id=ap1" })
  })
})

let root: Root
let host: HTMLDivElement
const onChanged = vi.fn()
const onOpenChange = vi.fn()

async function flush() {
  await act(async () => {
    await new Promise((r) => setTimeout(r, 0))
  })
}
async function open(goal: GoalRecord = draft) {
  await act(async () => {
    root.render(<GoalPromotionDialog goal={goal} scope={SCOPE} open onOpenChange={onOpenChange} onChanged={onChanged} />)
  })
  await flush()
}
const button = (label: string) => Array.from(document.querySelectorAll("button")).find((b) => b.textContent === label) as HTMLButtonElement | undefined
const text = () => document.body.textContent ?? ""
async function click(label: string) {
  const b = button(label)
  if (!b) throw new Error(`Missing button: ${label}`)
  await act(async () => b.click())
  await flush()
}
function setValue(el: HTMLInputElement | HTMLSelectElement, value: string) {
  const proto = el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype
  act(() => {
    Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(el, value)
    el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }))
  })
}

beforeEach(() => {
  host = document.createElement("div")
  document.body.appendChild(host)
  root = createRoot(host)
  mocks.resolve.mockReset()
  mocks.promote.mockReset()
  onChanged.mockReset()
  onOpenChange.mockReset()
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  document.body.innerHTML = ""
})

describe("make a goal measurable", () => {
  it("previews with Core, then promotes exactly what was previewed", async () => {
    mocks.resolve.mockResolvedValue(preview())
    mocks.promote.mockResolvedValue({ objectiveId: "g1", status: "promoted" })
    await open()
    expect(mocks.resolve).toHaveBeenCalledWith("g1", {}, SCOPE)
    expect(text()).toContain("Meeting follow-up")
    await click("Make it measurable")
    expect(mocks.promote).toHaveBeenCalledWith(
      "g1",
      { expectedUpdatedAt: "2026-12-01T10:00:00+00:00", metricKey: "meetings_booked", target: 30, period: "month", confirmed: true },
      SCOPE,
    )
    expect(text()).toContain("This goal is now measured by Gravitre")
    expect(document.querySelector('a[href="/goals/g1"]')).not.toBeNull()
    expect(onChanged).toHaveBeenCalledTimes(1)
  })

  it("asks for a new preview when the person changes the target", async () => {
    mocks.resolve.mockResolvedValueOnce(preview()).mockResolvedValueOnce(preview({ target: { value: 40, relative: false, period: "month" } }))
    await open()
    setValue(document.querySelector('input[type="number"]') as HTMLInputElement, "40")
    expect(button("Make it measurable")).toBeUndefined()
    await click("Preview")
    expect(mocks.resolve).toHaveBeenLastCalledWith("g1", { metricKey: "meetings_booked", target: 40, period: "month" }, SCOPE)
    expect(button("Make it measurable")).toBeDefined()
  })

  it("needs an absolute number when the goal states a change", async () => {
    mocks.resolve.mockResolvedValue(preview({ target: { value: 24, requested: 20, relative: true, period: "quarter" } }))
    await open()
    expect(text()).toContain("Enter the number to reach")
    expect(button("Make it measurable")).toBeUndefined()
    expect(button("Preview")?.disabled).toBe(true)
  })

  it("offers a reload when the goal changed (409)", async () => {
    mocks.resolve.mockResolvedValue(preview())
    mocks.promote.mockRejectedValue(new ApiRequestError("Goal changed or promotion does not match", 409, {}))
    await open()
    await click("Make it measurable")
    expect(text()).toContain("This goal changed since you opened it")
    await click("Reload goals")
    expect(onChanged).toHaveBeenCalledTimes(1)
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it("settles an unknown outcome by asking Core again", async () => {
    mocks.resolve.mockResolvedValueOnce(preview()).mockResolvedValueOnce({ status: "resolved", objectiveId: "g1" })
    mocks.promote.mockRejectedValue(new ApiRequestError("Bad gateway", 502, {}))
    await open()
    await click("Make it measurable")
    expect(mocks.resolve).toHaveBeenLastCalledWith("g1", {}, SCOPE)
    expect(text()).toContain("This goal is now measured by Gravitre")
    expect(onChanged).toHaveBeenCalledTimes(1)
  })

  it("says nothing changed when Core confirms the promotion didn't happen", async () => {
    mocks.resolve.mockResolvedValueOnce(preview()).mockResolvedValueOnce(preview())
    mocks.promote.mockRejectedValue(new TypeError("Failed to fetch"))
    await open()
    await click("Make it measurable")
    expect(text()).toContain("It wasn't made measurable. Nothing changed")
    expect(onChanged).not.toHaveBeenCalled()
  })

  it("explains a role refusal without retrying", async () => {
    mocks.resolve.mockResolvedValue(preview())
    mocks.promote.mockRejectedValue(new ApiRequestError("Organization administrator required", 403, {}))
    await open()
    await click("Make it measurable")
    expect(text()).toContain("Only owners and admins can make a goal measurable")
    expect(mocks.promote).toHaveBeenCalledTimes(1)
    expect(mocks.resolve).toHaveBeenCalledTimes(1)
  })
})
