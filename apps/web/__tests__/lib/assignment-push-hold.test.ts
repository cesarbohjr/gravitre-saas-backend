// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from "vitest"
import { clearPushHold, corePushRecord, pushHoldState, readPushHold, writePushHold } from "@/lib/assignments/push-hold"
import type { AgentJob } from "@/hooks/use-async-job"

const job = (result: Record<string, unknown>) => ({ jobId: "j", status: "completed", result }) as unknown as AgentJob
const A = JSON.stringify(["user", '["org","production"]'])
const B = JSON.stringify(["user", '["other-org","production"]'])

beforeEach(() => {
  window.localStorage.clear()
})

describe("Push hold", () => {
  it("Core's own outcome_uncertain record holds, with or without a remembered push", () => {
    const record = corePushRecord(job({ push_status: "outcome_uncertain", push_attempted_at: "t1", pushed_at: "t0" }))
    expect(pushHoldState(record, null)).toBe("core_uncertain")
    expect(pushHoldState(record, { baselinePushedAt: "t0", heldAt: "x" })).toBe("core_uncertain")
  })

  it("a remembered push is released only by a delivery Core recorded after it", () => {
    const held = { baselinePushedAt: "t0", heldAt: "x" }
    expect(pushHoldState(corePushRecord(job({ push_status: "sent", pushed_at: "t0" })), held)).toBe("held")
    expect(pushHoldState(corePushRecord(job({})), held)).toBe("held")
    expect(pushHoldState(corePushRecord(job({ push_status: "sent", pushed_at: "t1" })), held)).toBe("reconciled")
    expect(pushHoldState(corePushRecord(job({ push_status: "sent", pushed_at: "t1" })), { baselinePushedAt: null, heldAt: "x" })).toBe("reconciled")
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
