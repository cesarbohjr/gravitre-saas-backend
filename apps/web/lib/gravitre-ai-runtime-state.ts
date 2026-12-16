/**
 * AI workspace runtime state — presentation derivation (3.0 Plus Slice 1).
 *
 * Every state is derived from values `AiWorkspace` already passes to the bridges.
 * Nothing here invents progress: if the runtime has not reported it, the state is
 * not shown. Approval rules mirror `ChatExecutionPanel` exactly so the status line
 * can never disagree with the panel that holds the Approve button.
 *
 * `resumed` has no production signal today (no bridge prop reports a resumed run),
 * so `deriveAiRuntimeState` never returns it. It exists for the vocabulary and for
 * clearly-labelled fixture previews only.
 */

import { parseLifecycleEnvelope } from "@/lib/lifecycle-envelope"

import type { ChatExecutionResult, ChatPendingTask } from "@/components/gravitre/assistant/chat-execution-panel"

export const AI_RUNTIME_STATES = [
  "idle",
  "streaming",
  "generating",
  "completed",
  "verifying",
  "uncertain",
  "cancelled",
  "needs_approval",
  "blocked",
  "failed",
  "partial",
  "resumed",
] as const

export type AiRuntimeState = (typeof AI_RUNTIME_STATES)[number]

/** States `deriveAiRuntimeState` can produce from production props. */
export const AI_RUNTIME_STATES_WITH_PRODUCTION_SIGNAL: readonly AiRuntimeState[] = AI_RUNTIME_STATES.filter(
  (state) => state !== "resumed",
)

export interface AiRuntimeStateInput {
  status: "ready" | "submitted" | "streaming" | "error"
  isStreaming?: boolean
  isBusy?: boolean
  dialogueMode?: string | null
  pendingTask?: ChatPendingTask | null
  executionResult?: ChatExecutionResult | null
  confirmExecuting?: boolean
  canApprove?: boolean
  canContinueAfterStop?: boolean
  /**
   * The result is the outcome of a governed write (an approved action). Its completion needs Core's
   * evidence: a decisive lifecycle envelope or attributed verification. Defaults to the result's own
   * `governed_write` marker. A read-only result keeps the legacy `success` reading (F-01).
   */
  governedWrite?: boolean
}

/** Same predicate `ChatExecutionPanel` uses to render the approval card. */
export function isApprovalPanelVisible(input: Pick<AiRuntimeStateInput, "dialogueMode" | "pendingTask">): boolean {
  return (
    (input.dialogueMode === "confirm" || input.dialogueMode === "awaiting_approval") &&
    Boolean(input.pendingTask?.type)
  )
}

/** Same predicate `ChatExecutionPanel` uses for "sent to an approver" copy. */
export function isQueuedForApprover(
  input: Pick<AiRuntimeStateInput, "dialogueMode" | "pendingTask" | "canApprove">,
): boolean {
  return (
    input.dialogueMode === "awaiting_approval" ||
    input.pendingTask?.status === "awaiting_admin_approval" ||
    (input.dialogueMode === "confirm" && !input.canApprove && input.pendingTask?.status !== "awaiting_confirm")
  )
}

function hasFailedStep(result: ChatExecutionResult): boolean {
  return (result.structured?.stepBreakdown ?? []).some((step) => step?.success === false)
}

export function deriveAiRuntimeState(input: AiRuntimeStateInput): AiRuntimeState {
  if (input.status === "error") return "failed"

  if (input.confirmExecuting) return "generating"

  if (isApprovalPanelVisible(input)) {
    return isQueuedForApprover(input) ? "blocked" : "needs_approval"
  }

  if (input.status === "streaming" || input.isStreaming) return "streaming"
  if (input.status === "submitted" || input.isBusy) return "generating"

  const result = input.executionResult
  const lifecycle = parseLifecycleEnvelope({ lifecycle_envelope: result?.lifecycle_envelope })
  const structured = result?.structured as Record<string, unknown> | null | undefined
  const proof = structured?.verification as Record<string, unknown> | undefined
  const code = String(result?.error_code || "").toLowerCase()
  const verificationStatus = String(structured?.verification_status || "").toLowerCase()
  const explicitlyUnverified = result?.outcome_verified === false &&
    (result.entity_type === "connector" || result.governed_write === true || input.governedWrite === true)
  if (["outcome_uncertain", "verification_inconclusive", "native_outcome_uncertain"].includes(code) ||
      verificationStatus === "inconclusive" || proof?.terminal_inconclusive === true) return "uncertain"
  if (lifecycle) {
    if (lifecycle.customerStage === "uncertain") return "uncertain"
    // Core can cancel or fail an action whose effect it couldn't confirm (envelope `uncertain`).
    // That is not "cancelled" or "failed": part of it may have run, so it is never retried from here.
    if (lifecycle.uncertain && !(lifecycle.customerStage === "verified" && lifecycle.executionVerified)) return "uncertain"
    if (lifecycle.customerStage === "verifying") return "verifying"
    if (lifecycle.customerStage === "cancelled") return "cancelled"
    if (lifecycle.customerStage === "failed") return "failed"
    if (lifecycle.customerStage === "verified") return lifecycle.executionVerified && !explicitlyUnverified ? "completed" : "verifying"
    if (lifecycle.customerStage === "accepted") return "verifying"
  }
  if (result && result.success === false) return "failed"

  if (input.canContinueAfterStop) return "partial"

  if (result && result.success === true) {
    const vendorProof = structured?.vendor_verification as Record<string, unknown> | undefined
    const evidence = vendorProof ?? proof
    const attributed = evidence?.verified === true && Boolean(
      evidence.method || evidence.kind || evidence.read_action || evidence.mode,
    )
    if (explicitlyUnverified || ["pending", "unverified", "verifying"].includes(verificationStatus)) return hasFailedStep(result) ? "partial" : "verifying"
    if ((proof?.required === true || vendorProof) && !attributed) return "verifying"
    // F-01: a governed write with `success: true` but no decisive envelope and no attributed
    // verification was accepted, not confirmed. Only a read-only result keeps the legacy reading.
    const governed = input.governedWrite ?? result.governed_write === true
    if (governed && !attributed) return hasFailedStep(result) ? "partial" : "verifying"
    return hasFailedStep(result) ? "partial" : "completed"
  }

  return "idle"
}

export const AI_RUNTIME_STATE_COPY: Record<AiRuntimeState, { label: string; detail: string }> = {
  idle: { label: "Ready", detail: "Waiting for your next instruction." },
  streaming: { label: "Responding", detail: "The reply is streaming in." },
  generating: { label: "Working", detail: "Gravitre is working on this turn." },
  verifying: { label: "Checking result", detail: "The provider has not yet confirmed the outcome." },
  uncertain: { label: "Outcome unconfirmed", detail: "Review the evidence before retrying this action." },
  cancelled: { label: "Cancelled", detail: "The action was cancelled." },
  completed: { label: "Completed", detail: "The last action finished." },
  needs_approval: { label: "Needs your approval", detail: "Review the action below before it runs." },
  blocked: { label: "Waiting on an approver", detail: "Sent for approval. Nothing runs until it is approved." },
  failed: { label: "Did not complete", detail: "See the details below for what went wrong." },
  partial: { label: "Partially complete", detail: "Some steps did not finish. See the breakdown below." },
  resumed: { label: "Resumed", detail: "Picked up where the previous run stopped." },
}

/**
 * A result as every surface should read it: with Core's lifecycle envelope from `task_state` attached
 * when the result has none, and marked as a governed write when that envelope names the action being
 * run (`pending_invoke_action`). A result with no action keeps the read-only reading (F-01).
 */
export function withLifecycleEvidence(
  result: ChatExecutionResult | null | undefined,
  taskState: Record<string, unknown> | null | undefined,
): ChatExecutionResult | null {
  if (!result) return null
  const fromState = taskState && typeof taskState === "object" ? (taskState as { lifecycle_envelope?: unknown }).lifecycle_envelope : undefined
  const envelope = (result.lifecycle_envelope ?? (fromState && typeof fromState === "object" ? fromState : undefined)) as
    | Record<string, unknown>
    | undefined
  const invoke = envelope && typeof envelope.pending_invoke_action === "string" ? envelope.pending_invoke_action.trim() : ""
  return {
    ...result,
    ...(envelope ? { lifecycle_envelope: envelope } : {}),
    ...(result.governed_write || invoke ? { governed_write: true } : {}),
  }
}

/**
 * A stored execution result worth putting on screen after a history or voice-turn refresh. A
 * write that answered only `{ success, message }` still counts: dropping it would leave the
 * previous turn's result (often "completed") on screen while Core is verifying this one (F-01).
 */
export function isDisplayableStoredResult(stored: ChatExecutionResult | null | undefined): stored is ChatExecutionResult {
  if (!stored || typeof stored !== "object") return false
  return Boolean(
    stored.artifacts?.length || stored.body || stored.title || typeof stored.success === "boolean" || stored.lifecycle_envelope,
  )
}
