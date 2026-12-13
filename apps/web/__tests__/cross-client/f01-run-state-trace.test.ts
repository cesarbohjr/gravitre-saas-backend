import { describe, expect, it } from "vitest"
import { toAssignment, STATUS } from "../../../desktop/src/lib/model"
import type { AgentJob } from "../../../desktop/src/lib/api"
import { mapJobToAssignment } from "@/lib/assignments-list"
import { deriveAiRuntimeState, withLifecycleEvidence } from "@/lib/gravitre-ai-runtime-state"
import { deriveGravitreHelperPresence } from "@/lib/gravitre-ai-presence"

/**
 * F-01 trace: one canonical Core run state, read by every visible client.
 * - Agent jobs: Core's write rollup `result.outcome.status` (outcome_verification.outcome_from_tool_calls).
 *   Readers: web Assignments (lib/assignments-list) and the desktop + phone companion model.
 * - Assistant writes: the conversation's `task_state.lifecycle_envelope` (lifecycle_envelope.build_lifecycle_envelope).
 *   Readers: web AI workspace runtime state and helper presence (shell, float and mobile sheet bridges read these).
 * No client may call a write finished unless Core proved it.
 */
const job = (outcome: Record<string, unknown> | null): AgentJob => ({
  jobId: "job-trace",
  kind: "agent",
  status: "completed",
  result: { task: { description: "Update the CRM contact" }, ...(outcome ? { outcome } : {}) },
  error: null,
  createdAt: "2026-12-13T10:00:00Z",
  finishedAt: "2026-12-13T10:01:00Z",
})

type Reading = { web: string; companion: string }
const read = (outcome: Record<string, unknown> | null): Reading => {
  const w = mapJobToAssignment(job(outcome) as never)
  const c = toAssignment(job(outcome))
  return { web: w.flag?.label === "Not confirmed" ? "unconfirmed" : w.status, companion: c.status }
}

describe("F-01 trace: agent job rollup, web and companions agree", () => {
  it.each([
    ["completed", { status: "completed", consequential: 1, verified: 1 }, { web: "completed", companion: "done" }],
    ["no writes (no rollup)", null, { web: "completed", companion: "done" }],
    ["verification_inconclusive", { status: "verification_inconclusive", unverified: 1 }, { web: "unconfirmed", companion: "unconfirmed" }],
    ["partial_success", { status: "partial_success" }, { web: "unconfirmed", companion: "unconfirmed" }],
    ["failed", { status: "failed", failed: 1 }, { web: "failed", companion: "failed" }],
  ])("%s", (_name, outcome, expected) => {
    expect(read(outcome)).toEqual(expected)
  })

  it("the companion label for an unproven job is never Done", () => {
    expect(STATUS[toAssignment(job({ status: "verification_inconclusive" })).status].label).toBe("Not confirmed")
  })
})

describe("F-01 trace: assistant write envelope, workspace and presence agree", () => {
  const legacy = { success: true, message: "Sent the email" }
  it.each([
    ["verifying", { customer_stage: "verifying", semantic_stage: "EXECUTED_UNVERIFIED", pending_invoke_action: "gmail.send" }, "verifying"],
    ["uncertain", { customer_stage: "uncertain", uncertain: true, semantic_stage: "OUTCOME_UNCERTAIN", pending_invoke_action: "gmail.send" }, "uncertain"],
    ["verified", { customer_stage: "verified", execution_verified: true, semantic_stage: "VERIFIED", pending_invoke_action: "gmail.send" }, "completed"],
  ])("%s envelope", (_name, envelope, expected) => {
    const result = withLifecycleEvidence(legacy, { lifecycle_envelope: envelope })
    const state = deriveAiRuntimeState({ status: "ready", executionResult: result })
    expect(state).toBe(expected)
    const presence = deriveGravitreHelperPresence({ approval: { executionResult: result } } as never)
    if (expected === "completed") expect(presence).not.toBe("unconfirmed")
    else expect(presence).not.toBe("completed")
  })
})
