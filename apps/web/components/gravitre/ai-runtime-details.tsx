"use client"

import { plainLabel } from "@/lib/display-names"
import { SupportReference } from "@/components/gravitre/support-reference"
import { useState, type ReactNode } from "react"
import type { UIMessage } from "ai"
import type { ChatExecutionResult, ChatPendingTask } from "@/components/gravitre/assistant/chat-execution-panel"
import { GravitreAIRuntimeStatus } from "@/components/gravitre/ai-runtime-status"
import { useAiSendFailure } from "@/lib/ai-send-failure"
import {
  GravitreInspector,
  GravitreInspectorFields,
  GravitreInspectorNotice,
  GravitreInspectorSection,
  type GravitreInspectorKind,
} from "@/components/gravitre/inspector"
import { AI_RUNTIME_STATE_COPY, deriveAiRuntimeState, type AiRuntimeState } from "@/lib/gravitre-ai-runtime-state"

/** States that describe a settled turn worth inspecting. Live states change too fast to read. */
export const INSPECTABLE: ReadonlySet<AiRuntimeState> = new Set(["completed", "failed", "partial", "uncertain", "needs_approval", "blocked"])

const ACTION_LABELS: Record<string, string> = {
  create_assignment: "Create an assignment", create_agent: "Create agent",
  create_workflow: "Create draft workflow", execute_workflow: "Run workflow",
  run_agent_task: "Run agent task", connector_orchestration: "Plan with several steps",
  connector_action: "Change in a connected app",
}
const STATUS_LABELS: Record<string, string> = {
  awaiting_plan_confirm: "Waiting for plan approval", awaiting_step_confirm: "Waiting for step approval",
  awaiting_confirm: "Waiting for approval", collecting: "Needs more detail", executing: "Running",
  completed: "Completed", cancelled: "Cancelled", failed: "Failed",
}

export function runtimeInspectorKind(state: AiRuntimeState): GravitreInspectorKind {
  if (state === "failed") return "error"
  if (state === "needs_approval" || state === "blocked") return "approval"
  return "task"
}

type Field = { label: string; value: ReactNode; mono?: boolean }

function present(fields: Array<Field | false | null | undefined>): Field[] {
  return fields.filter((f): f is Field => Boolean(f) && (f as Field).value !== undefined && (f as Field).value !== null && (f as Field).value !== "")
}

/**
 * Every field comes from values the bridges already receive from `AiWorkspace`.
 * Nothing is inferred: a field the runtime did not report is omitted, not guessed.
 */
export function runtimeInspectorFields({
  state,
  conversationId,
  messages,
  executionResult,
  pendingTask,
}: {
  state: AiRuntimeState
  conversationId?: string | null
  messages: UIMessage[]
  executionResult?: ChatExecutionResult | null
  pendingTask?: ChatPendingTask | null
}) {
  const turn = present([
    { label: "Status", value: AI_RUNTIME_STATE_COPY[state].label },
    !conversationId && { label: "Conversation", value: "Not saved yet" },
  ])
  const steps = executionResult?.structured?.stepBreakdown ?? []
  const failedSteps = steps.filter((s) => s?.success === false).length
  const resultState = deriveAiRuntimeState({ status: "ready", executionResult })
  const result = executionResult
    ? present([
        { label: "Outcome", value: resultState === "completed" ? "Succeeded" : resultState === "failed" ? "Failed" : resultState === "idle" ? undefined : AI_RUNTIME_STATE_COPY[resultState].label },
        { label: "Action", value: executionResult.task_label ?? executionResult.title },
        executionResult.success === false && { label: "Reason", value: executionResult.body || "No reason was given." },
        { label: "App", value: plainLabel(executionResult.integration) || undefined },
        Boolean(executionResult.entity_type) && { label: "Record", value: plainLabel(executionResult.entity_type) },
        steps.length > 0 && { label: "Steps", value: failedSteps ? `${steps.length - failedSteps} of ${steps.length} finished` : `${steps.length} finished` },
      ])
    : []
  const task = pendingTask
    ? present([
        { label: "Action", value: pendingTask.params?.label ?? ACTION_LABELS[pendingTask.type ?? ""] ?? "Requested action" },
        { label: "App", value: pendingTask.params?.integration === "platform" ? "Gravitre" : plainLabel(pendingTask.params?.integration) || undefined },
        { label: "Status", value: STATUS_LABELS[pendingTask.status ?? ""] ?? (plainLabel(pendingTask.status) || undefined) },
        { label: "Risk", value: plainLabel(pendingTask.params?.risk_level) || undefined },
        { label: "Reason", value: pendingTask.params?.approval_reason },
      ])
    : []
  return { turn, result, task }
}

/**
 * Runtime status line plus the shared inspector for the current turn. Approve and
 * Reject stay in the conversation's execution panel; the inspector only explains.
 */
export function GravitreAIRuntimeDetails({
  state,
  conversationId,
  messages,
  executionResult,
  pendingTask,
  inspectorSide = "right",
  quiet = false,
  onRetry,
  open: openFromMenu,
  onOpenChange,
}: {
  state: AiRuntimeState
  conversationId?: string | null
  messages: UIMessage[]
  executionResult?: ChatExecutionResult | null
  pendingTask?: ChatPendingTask | null
  inspectorSide?: "right" | "bottom"
  /** The conversation already shows this state, so it is only said to a screen reader. */
  quiet?: boolean
  /** Sends the unanswered message again. Offered only when nothing ran for it. */
  onRetry?: () => void
  /** Set when the details are also opened from a menu. */
  open?: boolean
  onOpenChange?: (open: boolean) => void
}) {
  const [openHere, setOpenHere] = useState(false)
  const open = openFromMenu ?? openHere
  const setOpen = onOpenChange ?? setOpenHere
  const sendFailure = useAiSendFailure()
  // Only a failed turn with no action result is a send failure; an action's own failure keeps its copy.
  const failedSend = state === "failed" && executionResult?.success !== false ? sendFailure : null
  const statusDetail = failedSend
    ? failedSend.answered
      ? `${failedSend.reason.replace(/[.!?]+$/, "")}. Your message wasn\u2019t answered.`
      : failedSend.reason
    : undefined
  const inspectable = INSPECTABLE.has(state)
  const kind = runtimeInspectorKind(state)
  const { turn, result, task } = runtimeInspectorFields({ state, conversationId, messages, executionResult, pendingTask })

  return (
    <>
      <GravitreAIRuntimeStatus
        className={quiet ? "sr-only" : undefined}
        state={state}
        detail={statusDetail}
        action={
          inspectable && !quiet ? (
            <span className="flex items-center gap-1">
            {failedSend?.answered && onRetry ? (
              <button type="button" onClick={onRetry} className="gc-btn">
                Try again
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => setOpen(true)}
              data-gravitre-ai-runtime-details=""
              className="rounded-sm px-1.5 py-0.5 text-[12.5px] font-medium text-[color:var(--g-text-secondary)] underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--g-brand)]/40"
            >
              Details
            </button>
            </span>
          ) : null
        }
      />
      {inspectable ? (
        <GravitreInspector
          open={open}
          onOpenChange={setOpen}
          kind={kind}
          side={inspectorSide}
          title={AI_RUNTIME_STATE_COPY[state].label}
          description={statusDetail ?? AI_RUNTIME_STATE_COPY[state].detail}
        >
          {state === "failed" ? (
            executionResult?.success === false ? (
              <GravitreInspectorNotice tone="error" title="The requested action did not complete">
                Gravitre got your message, but the action failed. Fix the problem below before you try again.
              </GravitreInspectorNotice>
            ) : failedSend?.answered ? (
              <GravitreInspectorNotice tone="error" title="Gravitre didn’t answer this message">
                {failedSend.reason.replace(/[.!?]+$/, "")}. Nothing was run for this message. Send it again once this is fixed.
              </GravitreInspectorNotice>
            ) : (
              <GravitreInspectorNotice tone="error" title="The reply was cut off">
                It may still have finished. Reopen the conversation to check before you try again.
              </GravitreInspectorNotice>
            )
          ) : state === "needs_approval" || state === "blocked" ? (
            <GravitreInspectorNotice tone="approval" title={AI_RUNTIME_STATE_COPY[state].label}>
              Approve or reject in the conversation. Nothing runs from this panel.
            </GravitreInspectorNotice>
          ) : null}
          <GravitreInspectorSection title="This message">
            <GravitreInspectorFields fields={turn} />
          </GravitreInspectorSection>
          {task.length > 0 ? (
            <GravitreInspectorSection title="Waiting">
              <GravitreInspectorFields fields={task} />
            </GravitreInspectorSection>
          ) : null}
          {result.length > 0 ? (
            <GravitreInspectorSection title="Result">
              <GravitreInspectorFields fields={result} />
            </GravitreInspectorSection>
          ) : null}
          <SupportReference
            ids={{
              Conversation: conversationId,
              Reply: [...messages].reverse().find((m) => m.role === "assistant")?.id,
              Record: executionResult?.entity_id,
              Run: executionResult?.structured?.runId,
              Approval: pendingTask?.params?.approval_id,
            }}
          />
        </GravitreInspector>
      ) : null}
    </>
  )
}
