/**
 * CR-7 `POST /api/goals/objectives/{id}/execute`, read for people. Core says what happened to each
 * plan step; nothing here infers a start Core didn't report.
 */
import { ApiRequestError, type ObjectiveExecution, type ObjectiveExecutionStep } from "@/lib/api"

export type StepTone = "ok" | "wait" | "stop"
export type ExecutionStepView = { label: string; detail: string | null; tone: StepTone }

function reasonText(reason: ObjectiveExecutionStep["reason"]): string | null {
  if (!reason) return null
  if (typeof reason === "string") return reason
  return typeof reason.message === "string" && reason.message.trim() ? reason.message : null
}

export function executionStepView(step: ObjectiveExecutionStep): ExecutionStepView {
  const reason = reasonText(step.reason)
  switch (step.state) {
    case "started": {
      const status = String(step.runStatus ?? "").toLowerCase()
      if (status.includes("approval")) return { label: "Started, waiting for approval", detail: "Nothing changes until someone who can approve it decides. The run is in this goal's ledger.", tone: "wait" }
      return { label: "Run started", detail: null, tone: "wait" }
    }
    case "existing_execution":
      return { label: "Already started by your earlier attempt", detail: "Nothing new was started for this step.", tone: "ok" }
    case "not_replayed":
      return { label: "Not started again", detail: "Your earlier attempt already handled this plan.", tone: "ok" }
    case "runnable":
      return { label: "Ready, not started", detail: reason, tone: "wait" }
    case "needs_setup":
      return { label: "Not started: the Play isn't installed", detail: "Open the Play to install it if you want this step too.", tone: "stop" }
    case "needs_action_mode":
      return { label: "Not started: the Play isn't allowed to act", detail: "Set it to act with approval or within policy.", tone: "stop" }
    case "needs_member_input":
      return { label: "Not started: choose the record it should change", detail: "Confirm the ticket and its new status on this page, then start again.", tone: "stop" }
    case "clarification_required": {
      const code = typeof step.reason === "object" && step.reason ? step.reason.code : undefined
      if (code === "binding_awaits_approval_integration")
        return { label: "Not started: the confirmed inputs can't run yet", detail: reason, tone: "stop" }
      return { label: "Not started: inputs are needed", detail: reason, tone: "stop" }
    }
    case "not_started":
      return { label: "Didn't start", detail: reason, tone: "stop" }
    default:
      return { label: "Not started", detail: reason, tone: "stop" }
  }
}

/** A step's display name. A plan-level answer (no Play) reads as "This plan". */
export function stepName(step: ObjectiveExecutionStep): string {
  return step.name?.trim() || "This plan"
}

/** Core's steps in the order a person needs them: what started, then what they can fix, then Plays nobody installed. */
export function startedFirst(steps: ObjectiveExecutionStep[]): ObjectiveExecutionStep[] {
  const rank = (s: ObjectiveExecutionStep) => (s.state === "started" ? 0 : s.state === "existing_execution" ? 1 : s.state === "needs_setup" ? 3 : 2)
  return [...steps].sort((a, b) => rank(a) - rank(b))
}

/** What Core did with one attempt, as one headline. */
export function executionHeadline(execution: ObjectiveExecution): string {
  const steps = execution.steps ?? []
  const started = steps.filter((s) => s.state === "started").length
  const existing = steps.filter((s) => s.state === "existing_execution").length
  if (started > 0) return started === 1 ? "1 run started" : `${started} runs started`
  if (existing > 0) return "Your earlier attempt already started this plan"
  return "No step started"
}

/**
 * Whether a start attempt may have reached Core without an answer coming back. Then the same
 * Idempotency-Key is reused for a retry. A request the page refused to send (the workspace
 * changed) or one Core answered with a 4xx did nothing: a later attempt is a new one.
 */
export function outcomeUnknown(err: unknown): boolean {
  if (err instanceof ApiRequestError) return err.status >= 500 || err.status === 408
  if (err instanceof TypeError) return true // fetch network failure
  if (err instanceof DOMException && err.name === "AbortError") return true
  return false
}

export function refusalMessage(err: unknown): string {
  if (err instanceof ApiRequestError) {
    if (err.status === 403) return "Your role can't start this plan. Viewers can see the plan; an owner, admin or member can start it."
    if (err.status === 404) return "This goal isn't in the current workspace. Nothing was started."
    if (err.status === 409) return err.message || "Core refused this start because the plan or workspace changed. Reload the page, then try again."
  }
  return err instanceof Error && err.message ? err.message : "The steps weren't started."
}
