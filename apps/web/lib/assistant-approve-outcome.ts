/**
 * What the assistant may say after someone approves a pending task.
 *
 * Core is the authority on whether the task ran. The words, the toast tone and the "Task
 * completed" notification all follow the runtime state derived from Core's answer, including
 * the lifecycle envelope Core returns in `task_state`. A request with no answer is never
 * described as a success or as a failure, and the Approve control is not offered again for it,
 * because the task may already be running.
 */

import { classifyWriteFailure } from "@/lib/write-outcome"
import { deriveAiRuntimeState, type AiRuntimeState } from "@/lib/gravitre-ai-runtime-state"
import { parseLifecycleEnvelope } from "@/lib/lifecycle-envelope"

import type { ChatExecutionResult } from "@/components/gravitre/assistant/chat-execution-panel"

export type ApproveAnswer = {
  success: boolean
  message?: string
  execution_result?: Record<string, unknown> | null
  task_state?: Record<string, unknown> | null
}

export type ApproveOutcome = {
  state: AiRuntimeState
  /** Core confirmed the task finished: the only case for a success toast or notification. */
  confirmedComplete: boolean
  toastTone: "success" | "info" | "error"
  toastText: string
  /** Reply text to use only when Core sent none. */
  fallbackReply: string
  /** The proposal changed or expired before it ran: reload the conversation to show the current one. */
  reloadState?: boolean
}

/** Core's reasons for refusing an Approve of a proposal that is no longer the one pending (C04 a1). */
const STALE_PROPOSAL = new Set(["pending_action_mismatch", "pending_expired"])
export const APPROVE_STALE_TEXT = "Nothing ran. This approval was for an earlier or expired version of the action; review the current one."

const trimStop = (text: string) => text.trim().replace(/[.\s]+$/, "")

/** Core's own sentence for that refusal (`error`, or `detail.message`), never its reason code. */
function staleProposalText(error: unknown): string {
  const payload = (error as { payload?: unknown }).payload as
    | { error?: unknown; message?: unknown; detail?: { message?: unknown } }
    | null
    | undefined
  for (const text of [payload?.error, payload?.message, payload?.detail?.message]) {
    if (typeof text === "string" && /\s/.test(text.trim())) return trimStop(text)
  }
  return ""
}

/** Core's reason when it refused an Approve because the proposal changed or expired, else null. */
export function staleProposalReason(error: unknown): string | null {
  if (!(error instanceof Error) || (error as { status?: unknown }).status !== 409) return null
  const payload = (error as { payload?: unknown }).payload as
    | { details?: { reason?: unknown }; detail?: { reason?: unknown } }
    | null
    | undefined
  const reason = payload?.details?.reason ?? payload?.detail?.reason
  return typeof reason === "string" && STALE_PROPOSAL.has(reason) ? reason : null
}

export const APPROVE_UNCONFIRMED_TEXT =
  "Submitted. Gravitre hasn't confirmed the result yet, so check the outcome before acting on it."
export const APPROVE_NOT_COMPLETED_TEXT = "This task did not complete."
export const APPROVE_CANCELLED_TEXT = "This task was cancelled."
export const APPROVE_PARTIAL_TEXT = "Part of this task did not complete. Check which steps ran."
export const APPROVE_CANCELLED_UNCERTAIN_TEXT =
  "This task was cancelled, but part of it may already have run. Check the outcome before trying again."
export const APPROVE_UNCERTAIN_TEXT =
  "We couldn't confirm whether this task ran. Don't approve it again: check Runs or reload this conversation first."

/** The execution result as the status line sees it, with Core's lifecycle envelope attached. */
export function approveResultWithLifecycle(answer: ApproveAnswer): ChatExecutionResult | null {
  const result = answer.execution_result
  if (!result) return null
  const envelope = answer.task_state?.lifecycle_envelope ?? (result as { lifecycle_envelope?: unknown }).lifecycle_envelope
  // Approving always concerns a governed write: completion needs Core's evidence (F-01).
  return { ...(result as ChatExecutionResult), lifecycle_envelope: envelope as Record<string, unknown> | undefined, governed_write: true }
}

export function describeApproveAnswer(answer: ApproveAnswer): ApproveOutcome {
  // The proposal changed between Core's check and the run: Core ran nothing (C04 a1).
  const code = (answer.execution_result as { error_code?: unknown } | null | undefined)?.error_code
  if (answer.success === false && typeof code === "string" && STALE_PROPOSAL.has(code)) {
    const text = answer.message ? `Nothing ran. ${trimStop(answer.message)}.` : APPROVE_STALE_TEXT
    return { state: "idle", confirmedComplete: false, toastTone: "info", toastText: text, fallbackReply: text, reloadState: true }
  }
  const result = approveResultWithLifecycle(answer)
  const state = result ? deriveAiRuntimeState({ status: "ready", executionResult: result }) : "idle"
  const confirmedComplete = state === "completed" && answer.success === true
  if (confirmedComplete) {
    return { state, confirmedComplete, toastTone: "success", toastText: answer.message || "Done.", fallbackReply: "Done." }
  }
  if (state === "failed" || (answer.success === false && state !== "cancelled" && state !== "uncertain")) {
    const text = answer.message || APPROVE_NOT_COMPLETED_TEXT
    return { state: "failed", confirmedComplete, toastTone: "error", toastText: text, fallbackReply: APPROVE_NOT_COMPLETED_TEXT }
  }
  if (state === "cancelled") {
    return { state, confirmedComplete, toastTone: "info", toastText: APPROVE_CANCELLED_TEXT, fallbackReply: APPROVE_CANCELLED_TEXT }
  }
  if (state === "partial") {
    return { state, confirmedComplete, toastTone: "info", toastText: APPROVE_PARTIAL_TEXT, fallbackReply: APPROVE_PARTIAL_TEXT }
  }
  if (state === "uncertain" && parseLifecycleEnvelope({ lifecycle_envelope: result?.lifecycle_envelope })?.customerStage === "cancelled") {
    return { state, confirmedComplete, toastTone: "info", toastText: APPROVE_CANCELLED_UNCERTAIN_TEXT, fallbackReply: APPROVE_CANCELLED_UNCERTAIN_TEXT }
  }
  // verifying, uncertain, or a success without a result to check: accepted, not confirmed.
  return { state, confirmedComplete, toastTone: "info", toastText: APPROVE_UNCONFIRMED_TEXT, fallbackReply: APPROVE_UNCONFIRMED_TEXT }
}

export type ApproveFailure = {
  message: string
  /** Offer Approve again only when Core refused or nothing was sent. */
  offerApproveAgain: boolean
  /** Drop this Approve and reload the conversation: Core holds a different proposal, or none. */
  reloadState?: boolean
}

export function describeApproveFailure(error: unknown, refusedText: (detail?: string) => string): ApproveFailure {
  // A 409 for a changed or expired proposal is a refusal before anything ran, not an existing request.
  if (staleProposalReason(error)) {
    const said = staleProposalText(error)
    return { message: said ? `Nothing ran. ${said}.` : APPROVE_STALE_TEXT, offerApproveAgain: false, reloadState: true }
  }
  const failure = classifyWriteFailure(error)
  switch (failure.kind) {
    case "not_sent":
      return {
        message: "Nothing was sent, because your workspace or environment changed. Reopen this conversation in the workspace it belongs to.",
        offerApproveAgain: true,
      }
    case "refused":
      return { message: refusedText(failure.detail), offerApproveAgain: true }
    case "existing":
      return {
        message: "Gravitre already has a request for this task. Check its status in Runs instead of approving again.",
        offerApproveAgain: false,
      }
    case "uncertain":
      return { message: APPROVE_UNCERTAIN_TEXT, offerApproveAgain: false }
  }
}
