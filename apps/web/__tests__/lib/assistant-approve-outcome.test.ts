import { describe, expect, it } from "vitest"

import {
  APPROVE_CANCELLED_TEXT,
  APPROVE_NOT_COMPLETED_TEXT,
  APPROVE_UNCERTAIN_TEXT,
  APPROVE_UNCONFIRMED_TEXT,
  describeApproveAnswer,
  describeApproveFailure,
} from "@/lib/assistant-approve-outcome"
import { ApiRequestError } from "@/lib/api"
import { RequestTimeoutError } from "@/lib/fetcher"

const envelope = (customer_stage: string, execution_verified = false) => ({
  lifecycle_envelope: { customer_stage, execution_verified },
})

const refused = (detail?: string) => `refused:${detail ?? ""}`

describe("describeApproveAnswer: Core's answer decides the words", () => {
  it("says done and notifies only when Core verified the result", () => {
    const outcome = describeApproveAnswer({
      success: true,
      message: "Contact updated.",
      execution_result: { success: true, body: "Updated." },
      task_state: envelope("verified", true),
    })
    expect(outcome.state).toBe("completed")
    expect(outcome.confirmedComplete).toBe(true)
    expect(outcome.toastTone).toBe("success")
  })

  it("does not call an accepted task complete when Core says success but the lifecycle is still accepted", () => {
    const outcome = describeApproveAnswer({
      success: true,
      message: "Task completed.",
      execution_result: { success: true, body: "Sent." },
      task_state: envelope("accepted"),
    })
    expect(outcome.confirmedComplete).toBe(false)
    expect(outcome.toastTone).toBe("info")
    expect(outcome.toastText).toBe(APPROVE_UNCONFIRMED_TEXT)
    expect(outcome.fallbackReply).not.toBe("Done.")
  })

  it("does not call a verified-but-unproven lifecycle complete", () => {
    const outcome = describeApproveAnswer({
      success: true,
      execution_result: { success: true },
      task_state: envelope("verified", false),
    })
    expect(outcome.state).toBe("verifying")
    expect(outcome.confirmedComplete).toBe(false)
  })

  it("reports a failed lifecycle as not completed even when the response says success", () => {
    const outcome = describeApproveAnswer({
      success: true,
      message: "Task completed.",
      execution_result: { success: true },
      task_state: envelope("failed"),
    })
    expect(outcome.state).toBe("failed")
    expect(outcome.confirmedComplete).toBe(false)
    expect(outcome.toastTone).toBe("error")
  })

  it("never falls back to 'Done.' when Core reports a failure without text", () => {
    const outcome = describeApproveAnswer({ success: false, execution_result: { success: false } })
    expect(outcome.fallbackReply).toBe(APPROVE_NOT_COMPLETED_TEXT)
    expect(outcome.toastTone).toBe("error")
  })

  it("keeps cancelled distinct from failed", () => {
    const outcome = describeApproveAnswer({
      success: false,
      execution_result: { success: false },
      task_state: envelope("cancelled"),
    })
    expect(outcome.state).toBe("cancelled")
    expect(outcome.toastText).toBe(APPROVE_CANCELLED_TEXT)
    expect(outcome.toastTone).toBe("info")
  })

  it("treats a success with no result to check as submitted, not done", () => {
    const outcome = describeApproveAnswer({ success: true, message: "OK" })
    expect(outcome.confirmedComplete).toBe(false)
    expect(outcome.toastText).toBe(APPROVE_UNCONFIRMED_TEXT)
  })

  it("reads an uncertain lifecycle as unconfirmed", () => {
    const outcome = describeApproveAnswer({
      success: true,
      execution_result: { success: true },
      task_state: envelope("uncertain"),
    })
    expect(outcome.state).toBe("uncertain")
    expect(outcome.confirmedComplete).toBe(false)
  })
})

describe("describeApproveFailure: no answer is never a refusal", () => {
  it("a timeout is uncertain and does not offer Approve again", () => {
    const failure = describeApproveFailure(new RequestTimeoutError(30_000), refused)
    expect(failure.offerApproveAgain).toBe(false)
    expect(failure.message).toBe(APPROVE_UNCERTAIN_TEXT)
  })

  it("a 5xx is uncertain and does not offer Approve again", () => {
    const failure = describeApproveFailure(new ApiRequestError("Bad gateway", 502, null), refused)
    expect(failure.offerApproveAgain).toBe(false)
    expect(failure.message).toBe(APPROVE_UNCERTAIN_TEXT)
  })

  it("a network failure is uncertain", () => {
    const failure = describeApproveFailure(new TypeError("Failed to fetch"), refused)
    expect(failure.offerApproveAgain).toBe(false)
  })

  it("a Core refusal shows Core's reason and leaves Approve available", () => {
    const failure = describeApproveFailure(new ApiRequestError("Approver role required", 403, null), refused)
    expect(failure.offerApproveAgain).toBe(true)
    expect(failure.message).toBe("refused:Approver role required")
  })

  it("a 409 points at the existing request instead of offering another approval", () => {
    const failure = describeApproveFailure(new ApiRequestError("exists", 409, null), refused)
    expect(failure.offerApproveAgain).toBe(false)
    expect(failure.message).toMatch(/already has a request/)
  })
})
