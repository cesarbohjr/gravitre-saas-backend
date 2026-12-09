import { describe, expect, it } from "vitest"
import { deriveAiRuntimeState, AI_RUNTIME_STATE_COPY } from "@/lib/gravitre-ai-runtime-state"
import { APPROVE_CANCELLED_TEXT, APPROVE_CANCELLED_UNCERTAIN_TEXT, describeApproveAnswer } from "@/lib/assistant-approve-outcome"

/**
 * Core's lifecycle envelope (backend/app/services/lifecycle_envelope.py) carries `uncertain`
 * beside `customer_stage`. A cancelled or failed action whose effect Core couldn't confirm is
 * shown as unconfirmed, the same in chat and in the Voice status line, never as plainly cancelled.
 */
const envelope = (customer_stage: string, uncertain: boolean, extra: Record<string, unknown> = {}) => ({
  success: false,
  execution_result: { success: false, lifecycle_envelope: { customer_stage, semantic_stage: customer_stage.toUpperCase(), execution_verified: false, uncertain, ...extra } },
})
const stateOf = (a: ReturnType<typeof envelope>) => deriveAiRuntimeState({ status: "ready", executionResult: a.execution_result as never })

describe("Cancelled or failed with an uncertain effect", () => {
  it("cancelled + uncertain is unconfirmed, and says part of it may have run", () => {
    const answer = envelope("cancelled", true)
    expect(stateOf(answer)).toBe("uncertain")
    const out = describeApproveAnswer(answer)
    expect(out.toastText).toBe(APPROVE_CANCELLED_UNCERTAIN_TEXT)
    expect(out.toastText).not.toMatch(/nothing was (sent|done|changed)/i)
    expect(out.confirmedComplete).toBe(false)
  })

  it("failed + uncertain is unconfirmed, not 'did not complete'", () => {
    const answer = envelope("failed", true)
    expect(stateOf(answer)).toBe("uncertain")
    expect(describeApproveAnswer(answer).toastText).not.toBe("This task did not complete.")
  })

  it("the status line copy for that state doesn't say cancelled", () => {
    expect(AI_RUNTIME_STATE_COPY.uncertain.label).toBe("Outcome unconfirmed")
  })

  it("control: a plain cancel stays cancelled", () => {
    const answer = envelope("cancelled", false)
    expect(stateOf(answer)).toBe("cancelled")
    expect(describeApproveAnswer(answer).toastText).toBe(APPROVE_CANCELLED_TEXT)
  })

  it("control: a verified execution stays completed even if the flag is set", () => {
    const answer = { success: true, execution_result: { success: true, lifecycle_envelope: { customer_stage: "verified", semantic_stage: "VERIFIED", execution_verified: true, uncertain: true } } }
    expect(deriveAiRuntimeState({ status: "ready", executionResult: answer.execution_result as never })).toBe("completed")
  })
})
