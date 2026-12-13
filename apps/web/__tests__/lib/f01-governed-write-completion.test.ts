import { describe, expect, it } from "vitest"

import { APPROVE_UNCONFIRMED_TEXT, describeApproveAnswer } from "@/lib/assistant-approve-outcome"
import { deriveAiRuntimeState } from "@/lib/gravitre-ai-runtime-state"
import { deriveGravitreHelperPresence } from "@/lib/gravitre-ai-presence"

/**
 * F-01 (Front audit on 44cff6193): a governed write that comes back with `success: true`, no usable
 * lifecycle envelope and no attributed verification must not read as confirmed execution: no
 * "Completed" status, no success toast, no "Task completed" notification. A read-only result keeps
 * its existing compatibility reading.
 */
const legacySuccess = { success: true, body: "Sent the email." }

describe("F-01: approving a governed write needs Core's completion evidence", () => {
  it("legacy success with no envelope and no verification is submitted, not done", () => {
    const outcome = describeApproveAnswer({ success: true, message: "Task completed.", execution_result: legacySuccess })
    expect(outcome.confirmedComplete).toBe(false)
    expect(outcome.state).toBe("verifying")
    expect(outcome.toastTone).toBe("info")
    expect(outcome.toastText).toBe(APPROVE_UNCONFIRMED_TEXT)
  })

  it("a task_state with no lifecycle envelope is still not evidence", () => {
    const outcome = describeApproveAnswer({ success: true, execution_result: legacySuccess, task_state: { pending_task: null } })
    expect(outcome.confirmedComplete).toBe(false)
  })

  it.each([
    ["an unknown customer stage", { customer_stage: "done", execution_verified: true }],
    ["a non-object envelope", "verified"],
    ["an empty envelope", {}],
  ])("a malformed envelope (%s) is not evidence", (_label, lifecycle_envelope) => {
    const outcome = describeApproveAnswer({ success: true, execution_result: legacySuccess, task_state: { lifecycle_envelope } })
    expect(outcome.confirmedComplete).toBe(false)
    expect(outcome.toastTone).toBe("info")
  })

  it("verification that claims success without saying how is not evidence", () => {
    const outcome = describeApproveAnswer({
      success: true,
      execution_result: { ...legacySuccess, structured: { verification: { required: true, verified: true } } },
    })
    expect(outcome.confirmedComplete).toBe(false)
  })

  it("a stale success can't outrank a later uncertain envelope", () => {
    const outcome = describeApproveAnswer({
      success: true,
      execution_result: legacySuccess,
      task_state: { lifecycle_envelope: { customer_stage: "uncertain", semantic_stage: "OUTCOME_UNCERTAIN" } },
    })
    expect(outcome.confirmedComplete).toBe(false)
    expect(outcome.state).toBe("uncertain")
  })

  it("Core's verified envelope is evidence", () => {
    const outcome = describeApproveAnswer({
      success: true,
      execution_result: legacySuccess,
      task_state: { lifecycle_envelope: { customer_stage: "verified", execution_verified: true } },
    })
    expect(outcome.confirmedComplete).toBe(true)
    expect(outcome.toastTone).toBe("success")
  })

  it("attributed provider verification is evidence", () => {
    const outcome = describeApproveAnswer({
      success: true,
      execution_result: { ...legacySuccess, structured: { verification: { required: true, verified: true, method: "read_back" } } },
    })
    expect(outcome.confirmedComplete).toBe(true)
  })
})

describe("F-01: every surface reads a governed result the same way", () => {
  it("the status line shows 'Checking result' for a governed legacy success", () => {
    expect(deriveAiRuntimeState({ status: "ready", executionResult: { ...legacySuccess, governed_write: true } })).toBe("verifying")
    expect(deriveAiRuntimeState({ status: "ready", executionResult: legacySuccess, governedWrite: true })).toBe("verifying")
  })

  it("a read-only result keeps its compatibility reading", () => {
    expect(deriveAiRuntimeState({ status: "ready", executionResult: legacySuccess })).toBe("completed")
  })

  it("a governed result with failed steps is still never 'Completed'", () => {
    const state = deriveAiRuntimeState({
      status: "ready",
      executionResult: { success: true, governed_write: true, structured: { stepBreakdown: [{ success: false }] } },
    })
    expect(state).not.toBe("completed")
  })

  it("the helper presence says unconfirmed, not complete", () => {
    expect(deriveGravitreHelperPresence({ approval: { executionResult: { ...legacySuccess, governed_write: true } } })).toBe("unconfirmed")
  })
})

describe("F-01: streamed and reloaded results carry Core's evidence", () => {
  // Imported lazily so the helper's absence fails only this block.
  it("a streamed write result with an unverified envelope is not 'Completed'", async () => {
    const { withLifecycleEvidence } = await import("@/lib/gravitre-ai-runtime-state")
    const streamed = withLifecycleEvidence(legacySuccess, {
      lifecycle_envelope: { customer_stage: "verifying", semantic_stage: "EXECUTED_UNVERIFIED", pending_invoke_action: "gmail.send" },
    })
    expect(streamed?.governed_write).toBe(true)
    expect(deriveAiRuntimeState({ status: "ready", executionResult: streamed })).toBe("verifying")
  })

  it("a write named by the envelope but with no decisive stage still needs evidence", async () => {
    const { withLifecycleEvidence } = await import("@/lib/gravitre-ai-runtime-state")
    const streamed = withLifecycleEvidence(legacySuccess, { lifecycle_envelope: { pending_invoke_action: "hubspot.update_contact" } })
    expect(deriveAiRuntimeState({ status: "ready", executionResult: streamed })).toBe("verifying")
  })

  it("a reloaded write that Core verified reads as completed", async () => {
    const { withLifecycleEvidence } = await import("@/lib/gravitre-ai-runtime-state")
    const stored = withLifecycleEvidence(legacySuccess, {
      lifecycle_envelope: { customer_stage: "verified", execution_verified: true, pending_invoke_action: "gmail.send" },
    })
    expect(deriveAiRuntimeState({ status: "ready", executionResult: stored })).toBe("completed")
  })

  it("a read with no action keeps the read-only reading", async () => {
    const { withLifecycleEvidence } = await import("@/lib/gravitre-ai-runtime-state")
    const read = withLifecycleEvidence(legacySuccess, { lifecycle_envelope: { customer_stage: "accepted", semantic_stage: "PREPARED", pending_invoke_action: null } })
    expect(read?.governed_write).toBeUndefined()
  })

  it("never drops an envelope the result already carries", async () => {
    const { withLifecycleEvidence } = await import("@/lib/gravitre-ai-runtime-state")
    const own = { customer_stage: "uncertain", semantic_stage: "OUTCOME_UNCERTAIN" }
    const result = withLifecycleEvidence({ ...legacySuccess, lifecycle_envelope: own }, { lifecycle_envelope: { customer_stage: "verified", execution_verified: true } })
    expect(result?.lifecycle_envelope).toBe(own)
    expect(withLifecycleEvidence(null, {})).toBeNull()
  })
})

describe("F-01: a voice turn's thin write result replaces the previous result on refresh", () => {
  it("keeps a { success, message } write so the last turn's 'completed' isn't left on screen", async () => {
    const { isDisplayableStoredResult, withLifecycleEvidence } = await import("@/lib/gravitre-ai-runtime-state")
    const thin = { success: true, message: "Sent the email" }
    expect(isDisplayableStoredResult(thin)).toBe(true)
    const shown = withLifecycleEvidence(thin, { lifecycle_envelope: { customer_stage: "verifying", pending_invoke_action: "gmail.send" } })
    expect(deriveAiRuntimeState({ status: "ready", executionResult: shown })).toBe("verifying")
  })

  it("still ignores an empty or missing stored result", async () => {
    const { isDisplayableStoredResult } = await import("@/lib/gravitre-ai-runtime-state")
    expect(isDisplayableStoredResult(null)).toBe(false)
    expect(isDisplayableStoredResult(undefined)).toBe(false)
    expect(isDisplayableStoredResult({} as never)).toBe(false)
    expect(isDisplayableStoredResult({ title: "Report" } as never)).toBe(true)
  })
})
