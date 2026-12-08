// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { clearPushHold, corePushRecord, pushHoldState, readPushHold, writePushHold } from "@/lib/assignments/push-hold"
import type { AgentJob } from "@/hooks/use-async-job"

const job = (result: Record<string, unknown>) => ({ jobId: "j", status: "completed", result }) as unknown as AgentJob
const A = JSON.stringify(["user", '["org","production"]'])
const B = JSON.stringify(["user", '["other-org","production"]'])

beforeEach(() => {
  window.localStorage.clear()
})
afterEach(() => {
  vi.restoreAllMocks()
})

describe("Push hold", () => {
  it("Core's own outcome_uncertain record holds, with or without a remembered push", () => {
    const record = corePushRecord(job({ push_status: "outcome_uncertain", push_attempted_at: "t1", pushed_at: "t0" }))
    expect(pushHoldState(record, null)).toBe("core_uncertain")
    expect(pushHoldState(record, { baselinePushedAt: "t0", heldAt: "x" })).toBe("core_uncertain")
  })

  it("a remembered push is released only by a delivery Core recorded after it", () => {
    const held = { baselinePushedAt: "2026-12-01T07:00:00Z", heldAt: "x" }
    expect(pushHoldState(corePushRecord(job({ push_status: "sent", pushed_at: "2026-12-01T07:00:00Z" })), held)).toBe("held")
    expect(pushHoldState(corePushRecord(job({})), held)).toBe("held")
    expect(pushHoldState(corePushRecord(job({ push_status: "sent", pushed_at: "2026-12-08T07:10:00Z" })), held)).toBe("reconciled")
    expect(pushHoldState(corePushRecord(job({ push_status: "sent", pushed_at: "2026-12-08T07:10:00Z" })), { baselinePushedAt: null, heldAt: "x" })).toBe("reconciled")
  })

  it("an older, equal or unreadable delivery time from Core keeps the hold", () => {
    const held = { baselinePushedAt: "2026-12-08T07:10:00Z", heldAt: "x" }
    const state = (pushed_at: unknown) => pushHoldState(corePushRecord(job({ push_status: "sent", pushed_at })), held)
    expect(state("2026-12-01T07:00:00Z")).toBe("held") // older: a stale read
    expect(state("2026-12-08T07:10:00Z")).toBe("held") // equal
    expect(state("2026-12-08T07:10:00.000+00:00")).toBe("held") // the same instant, written another way
    expect(state("2026-12-08T09:10:00+02:00")).toBe("held") // the same instant in another zone
    expect(state("not a time")).toBe("held")
    expect(state(1765177800000)).toBe("held") // not a string
    expect(state("2026-12-08T07:10:00.000400+00:00")).toBe("held") // later only below a millisecond
    expect(state("2026-12-08T07:10:01.123456+00:00")).toBe("reconciled") // Core's microsecond format, later
  })

  it("an unreadable remembered time is never released by a comparison", () => {
    const held = { baselinePushedAt: "garbled", heldAt: "x" }
    expect(pushHoldState(corePushRecord(job({ push_status: "sent", pushed_at: "2030-01-01T00:00:00Z" })), held)).toBe("held")
  })

  it("control: nothing remembered and no uncertain record is not held", () => {
    expect(pushHoldState(corePushRecord(job({ push_status: "sent", pushed_at: "t0" })), null)).toBe("none")
  })

  it("is kept per user and workspace, per assignment", () => {
    writePushHold(A, "j1", "t0")
    expect(readPushHold(A, "j1")).toMatchObject({ baselinePushedAt: "t0" })
    expect(readPushHold(B, "j1")).toBeNull()
    expect(readPushHold(A, "j2")).toBeNull()
    writePushHold(A, "j2", null)
    clearPushHold(A, "j1")
    expect(readPushHold(A, "j1")).toBeNull()
    expect(readPushHold(A, "j2")).toMatchObject({ baselinePushedAt: null })
  })

  it("unreadable storage reads as nothing remembered, and the destination comes from Core's record", () => {
    window.localStorage.setItem(`gravitre:assignment-push-holds:v1:${A}`, "{not json")
    expect(readPushHold(A, "j1")).toBeNull()
    expect(corePushRecord(job({ push_destination: "Slack", destination: "export" })).destination).toBe("Slack")
  })
})

describe("Saving a hold", () => {
  it("reports true only when the hold reads back", () => {
    expect(writePushHold(A, "j1", null)).toBe(true)
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("Quota exceeded", "QuotaExceededError") })
    expect(writePushHold(A, "j2", null)).toBe(false)
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => undefined)
    expect(writePushHold(A, "j3", null)).toBe(false)
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new DOMException("denied", "SecurityError") })
    expect(writePushHold(A, "j4", null)).toBe(false)
  })
})
