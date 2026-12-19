import { beforeEach, describe, expect, it, vi } from "vitest"

const { apiFetch } = vi.hoisted(() => ({ apiFetch: vi.fn() }))
vi.mock("@/lib/fetcher", async (actual) => ({ ...(await actual<typeof import("@/lib/fetcher")>()), apiFetch }))

import { ApiRequestError, assistantApi } from "@/lib/api"
import { APPROVE_STALE_TEXT, describeApproveAnswer, describeApproveFailure, staleProposalReason } from "@/lib/assistant-approve-outcome"

// Core C04 a1 (development 28e626e20): an Approve in chat names the proposal it approves, and Core
// refuses (409) a confirm for an older, revised or expired proposal before anything runs.
const refused = (detail?: string) => `refused:${detail ?? ""}`

describe("chat Approve names the proposal (C04 a1)", () => {
  beforeEach(() => apiFetch.mockReset())

  it("sends pending_action_id with the confirm when the proposal has an id", async () => {
    apiFetch.mockResolvedValue(Response.json({ success: true, message: "ok" }))
    await assistantApi.executeConversationTask("conv-1", "pa-7")
    expect(apiFetch).toHaveBeenCalledOnce()
    const [url, init] = apiFetch.mock.calls[0]
    expect(url).toContain("/api/assistant/conversation/conv-1/execute")
    expect(JSON.parse(init.body)).toEqual({ confirm: true, pending_action_id: "pa-7" })
  })

  it("keeps the old body when Core sent no id yet", async () => {
    apiFetch.mockResolvedValue(Response.json({ success: true, message: "ok" }))
    await assistantApi.executeConversationTask("conv-1", null)
    expect(JSON.parse(apiFetch.mock.calls[0][1].body)).toEqual({ confirm: true })
  })

  it("a 409 for a revised proposal says nothing ran, drops this Approve and reloads the conversation", async () => {
    const body = {
      success: false,
      error: "That approval is for an earlier version of this action. Review the current one and approve it again.",
      code: "conflict",
      details: { reason: "pending_action_mismatch" },
    }
    apiFetch.mockResolvedValue(Response.json(body, { status: 409 }))
    const error = await assistantApi.executeConversationTask("conv-1", "pa-old").catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiRequestError)
    expect(staleProposalReason(error)).toBe("pending_action_mismatch")
    const failure = describeApproveFailure(error, refused)
    expect(failure).toEqual({
      message: "Nothing ran. That approval is for an earlier version of this action. Review the current one and approve it again.",
      offerApproveAgain: false,
      reloadState: true,
    })
    // Exactly one request: nothing is retried.
    expect(apiFetch).toHaveBeenCalledOnce()
  })

  it("an expired proposal is read the same way, from either error shape", () => {
    const expired = new ApiRequestError("Request failed: 409", 409, { detail: { reason: "pending_expired" } })
    expect(describeApproveFailure(expired, refused)).toEqual({ message: APPROVE_STALE_TEXT, offerApproveAgain: false, reloadState: true })
  })

  it("any other 409 still points at the existing request", () => {
    const other = new ApiRequestError("exists", 409, { details: { reason: "already_running" } })
    expect(staleProposalReason(other)).toBeNull()
    expect(describeApproveFailure(other, refused).reloadState).toBeUndefined()
    expect(describeApproveFailure(other, refused).offerApproveAgain).toBe(false)
  })

  it("a 200 whose run was stopped because the proposal changed is not a failure or a success", () => {
    const outcome = describeApproveAnswer({
      success: false,
      message: "That approval is for an earlier version of this action.",
      execution_result: { success: false, error_code: "pending_action_mismatch" },
    })
    expect(outcome).toMatchObject({ confirmedComplete: false, toastTone: "info", reloadState: true })
    expect(outcome.toastText).toBe("Nothing ran. That approval is for an earlier version of this action.")
  })
})
