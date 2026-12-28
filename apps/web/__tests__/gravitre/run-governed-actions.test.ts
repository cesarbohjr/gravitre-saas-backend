import { describe, expect, it } from "vitest"
import {
  graphApprovalMode, recoveryRunHref, runProgressPresentation, runRecoveryReceipt, canRunAgain,
} from "@/lib/runs/run-outcome-display"

describe("governed run detail actions", () => {
  it("offers single approval only after the scoped API explicitly returns no batch", () => {
    expect(graphApprovalMode("run-1", undefined, false)).toBe("checking")
    expect(graphApprovalMode("run-1", { batch: null }, true)).toBe("unavailable")
    expect(graphApprovalMode("run-1", { batch: { runId: "run-1" } }, true)).toBe("unavailable")
    expect(graphApprovalMode("run-1", { batch: { runId: "run-1" } }, false)).toBe("batch")
    expect(graphApprovalMode("run-1", { batch: null }, false)).toBe("single")
    expect(graphApprovalMode("run-1", { batch: { runId: "run-2" } }, false)).toBe("unavailable")
  })

  it("uses only a distinct canonical retry run, and offers it only for a finished run", () => {
    const original = "a2508bde-640c-4ed2-9a13-c0bbb1230001"
    const retry = "b2508bde-640c-4ed2-9a13-c0bbb1230002"
    expect(recoveryRunHref(original, retry)).toBe(`/runs/${retry}`)
    expect(recoveryRunHref(original, original.toUpperCase())).toBeNull()
    expect(recoveryRunHref(original, "https://example.com")).toBeNull()
    for (const status of ["running", "paused", "pending_approval", "awaiting_approval", "verifying"]) expect(canRunAgain(status)).toBe(false)
    expect(canRunAgain("failed")).toBe(true)
  })

  it("does not turn an unsuccessful or inconclusive recovery into a success receipt", () => {
    expect(runRecoveryReceipt("Step retry", { success: true, status: "failed" }).failed).toBe(true)
    expect(runRecoveryReceipt("Resume", { success: false }).failed).toBe(true)
    expect(runRecoveryReceipt("Resume", { status: "verification_inconclusive" }).message).toContain("inconclusive")
    expect(runRecoveryReceipt("Resume", { status: "completed" }).message).toContain("Check the run outcome")
    expect(runRecoveryReceipt("Resume", { status: "verifying" }).message).toContain("verification is in progress")
  })

  it("presents execution step counts without styling unverified outcomes as verified", () => {
    expect(runProgressPresentation("queued")).toEqual({ label: "Queued", tone: "neutral" })
    expect(runProgressPresentation("completed")).toEqual({ label: "Execution steps finished", tone: "neutral" })
    expect(runProgressPresentation("partial_success").tone).toBe("warning")
    expect(runProgressPresentation("verification_inconclusive").tone).toBe("warning")
    expect(runProgressPresentation("flagged_for_review").tone).toBe("warning")
  })
})
