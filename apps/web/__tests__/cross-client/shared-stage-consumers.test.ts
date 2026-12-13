import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { deriveAiRuntimeState, withLifecycleEvidence } from "@/lib/gravitre-ai-runtime-state"
import { lifecycleStatusLabel, parseLifecycleEnvelope } from "@/lib/lifecycle-envelope"

/**
 * Shared stage map: Core's semantic stages (backend/app/services/lifecycle_envelope.py CUSTOMER_STAGE)
 * read straight from Core's source, so a stage Core adds or renames fails here instead of being
 * guessed in the UI. Each stage's web reading is pinned; "completed" needs Core's verification.
 */
const core = readFileSync(join(__dirname, "../../../../backend/app/services/lifecycle_envelope.py"), "utf8")
const table = core.match(/CUSTOMER_STAGE: dict\[str, str\] = \{([\s\S]*?)\n\}/)?.[1] ?? ""
const CORE_STAGES = Object.fromEntries([...table.matchAll(/"([A-Z_]+)":\s*"([a-z]+)"/g)].map((m) => [m[1], m[2]]))

// Web AI workspace reading per stage (status pill, helper presence, toasts, notification gate).
const WEB: Record<string, { verified: string; unverified: string }> = {
  PREPARED: { verified: "verifying", unverified: "verifying" },
  AWAITING_APPROVAL: { verified: "verifying", unverified: "verifying" },
  APPROVED: { verified: "verifying", unverified: "verifying" },
  EXECUTING: { verified: "verifying", unverified: "verifying" },
  VERIFYING: { verified: "verifying", unverified: "verifying" },
  EXECUTED_UNVERIFIED: { verified: "verifying", unverified: "verifying" },
  VERIFIED: { verified: "completed", unverified: "verifying" },
  COMPLETED: { verified: "completed", unverified: "verifying" },
  FAILED: { verified: "failed", unverified: "failed" },
  REJECTED: { verified: "cancelled", unverified: "cancelled" },
  CANCELLED: { verified: "cancelled", unverified: "cancelled" },
  OUTCOME_UNCERTAIN: { verified: "uncertain", unverified: "uncertain" },
  AWAITING_RECONCILIATION: { verified: "uncertain", unverified: "uncertain" },
}

const read = (stage: string, executionVerified: boolean) => {
  const envelope = { semantic_stage: stage, customer_stage: CORE_STAGES[stage], execution_verified: executionVerified, pending_invoke_action: "gmail.send" }
  const result = withLifecycleEvidence({ success: true }, { lifecycle_envelope: envelope })
  return { state: deriveAiRuntimeState({ status: "ready", executionResult: result }), envelope }
}

describe("shared stages: Core's table and the web readings stay in step", () => {
  it("Core's stage table is readable and every stage has a web reading", () => {
    expect(Object.keys(CORE_STAGES).length).toBeGreaterThanOrEqual(13)
    expect(Object.keys(CORE_STAGES).sort()).toEqual(Object.keys(WEB).sort())
  })

  it.each(Object.keys(WEB))("%s", (stage) => {
    expect(read(stage, true).state).toBe(WEB[stage].verified)
    expect(read(stage, false).state).toBe(WEB[stage].unverified)
    const taskState = { lifecycle_envelope: read(stage, false).envelope }
    expect(parseLifecycleEnvelope(taskState)).not.toBeNull()
    // The task panel label never says verified without Core's verification.
    expect(lifecycleStatusLabel(taskState)).not.toBe("Result verified")
  })

  it("only VERIFIED and COMPLETED with Core's verification read as completed", () => {
    const done = Object.keys(WEB).filter((s) => read(s, true).state === "completed")
    expect(done.sort()).toEqual(["COMPLETED", "VERIFIED"])
    expect(Object.keys(WEB).filter((s) => read(s, false).state === "completed")).toEqual([])
  })
})
