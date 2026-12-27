"use client"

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
const INSPECTABLE: ReadonlySet<AiRuntimeState> = new Set(["completed", "failed", "partial", "uncertain", "needs_approval", "blocked"])

const ACTION_LABELS: Record<string, string> = {
  create_assignment: "Create Gravitre assignment", create_agent: "Create agent",
  create_workflow: "Create draft workflow", execute_workflow: "Run workflow",
  run_agent_task: "Run agent task", connector_orchestration: "Multi-step plan",
  connector_action: "Connected-app action",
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
  const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant")
  const turn = present([
    { label: "Status", value: AI_RUNTIME_STATE_COPY[state].label },
    { label: "Conversation", value: conversationId ?? "Not saved yet", mono: Boolean(conversationId) },
    lastAssistant && { label: "Last reply", value: lastAssistant.id, mono: true },
  ])
  const steps = executionResult?.structured?.stepBreakdown ?? []
  const failedSteps = steps.filter((s) => s?.success === false).length
  const resultState = deriveAiRuntimeState({ status: "ready", executionResult })
  const result = executionResult
    ? present([
        { label: "Outcome", value: resultState === "completed" ? "Succeeded" : resultState === "failed" ? "Failed" : resultState === "idle" ? undefined : AI_RUNTIME_STATE_COPY[resultState].label },
        { label: "Action", value: executionResult.task_label ?? executionResult.title },
        executionResult.success === false && { label: "Reason", value: executionResult.body || "The action failed before a more specific reason was returned." },
        { label: "Integration", value: executionResult.integration ?? undefined },
        Boolean(executionResult.entity_id) && {
          label: "Record",
          value: [executionResult.entity_type, executionResult.entity_id].filter(Boolean).join(" · "),
          mono: true,
        },
        { label: "Run", value: executionResult.structured?.runId ?? undefined, mono: true },
        steps.length > 0 && { label: "Steps", value: failedSteps ? `${steps.length - failedSteps} of ${steps.length} finished` : `${steps.length} finished` },
      ])
    : []
  const task = pendingTask
    ? present([
        { label: "Action", value: pendingTask.params?.label ?? ACTION_LABELS[pendingTask.type ?? ""] ?? "Requested action" },
        { label: "Integration", value: pendingTask.params?.integration === "platform" ? "Gravitre" : pendingTask.params?.integration },
        { label: "Status", value: STATUS_LABELS[pendingTask.status ?? ""] ?? pendingTask.status?.replaceAll("_", " ") },
        { label: "Risk", value: pendingTask.params?.risk_level },
        { label: "Reason", value: pendingTask.params?.approval_reason },
        { label: "Approval", value: pendingTask.params?.approval_id, mono: true },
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
}: {
  state: AiRuntimeState
  conversationId?: string | null
  messages: UIMessage[]
  executionResult?: ChatExecutionResult | null
  pendingTask?: ChatPendingTask | null
  inspectorSide?: "right" | "bottom"
}) {
  const [open, setOpen] = useState(false)
  const sendFailure = useAiSendFailure()
  // Only a failed turn with no action result is a send failure; an action's own failure keeps its copy.
  const failedSend = state === "failed" && executionResult?.success !== false ? sendFailure : null
  const statusDetail = failedSend
    ? failedSend.answered
      ? `${failedSend.reason.replace(/[.!?]+$/, "")}. Your message wasn\u2019t answered.`
      : failedSend.reason
    : undefined
  const inspectable = INSPECTABLE.has(state)
  // While a reply streams, the header pill and the shimmering line in the thread
  // already say so; a third band would only push the conversation down.
  const live = state === "streaming" || state === "generating"
  const kind = runtimeInspectorKind(state)
  const { turn, result, task } = runtimeInspectorFields({ state, conversationId, messages, executionResult, pendingTask })

  if (live) return null

  return (
    <>
      <GravitreAIRuntimeStatus
        state={state}
        detail={statusDetail}
        action={
          inspectable ? (
            <button
              type="button"
              onClick={() => setOpen(true)}
              data-gravitre-ai-runtime-details=""
              className="gvc-strip-action"
            >
              Details
            </button>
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
                Gravitre received the turn, but the action itself failed. The Result section below shows the action and record that failed; retry only after the underlying integration or action error is resolved.
              </GravitreInspectorNotice>
            ) : failedSend?.answered ? (
              <GravitreInspectorNotice tone="error" title="Gravitre didn’t answer this message">
                {failedSend.reason.replace(/[.!?]+$/, "")}. Gravitre replied with this before any answer started, so nothing was run for this message. Send it again once this is resolved.
              </GravitreInspectorNotice>
            ) : (
              <GravitreInspectorNotice tone="error" title="The reply connection ended before completion was confirmed">
                Gravitre did not receive a reliable browser-side completion signal. Reopen the conversation to recover any reply that was saved before retrying the action.
              </GravitreInspectorNotice>
            )
          ) : state === "needs_approval" || state === "blocked" ? (
            <GravitreInspectorNotice tone="approval" title={AI_RUNTIME_STATE_COPY[state].label}>
              Approve or reject in the conversation. Nothing runs from this panel.
            </GravitreInspectorNotice>
          ) : null}
          <GravitreInspectorSection title="Turn">
            <GravitreInspectorFields fields={turn} />
          </GravitreInspectorSection>
          {task.length > 0 ? (
            <GravitreInspectorSection title="Pending action">
              <GravitreInspectorFields fields={task} />
            </GravitreInspectorSection>
          ) : null}
          {result.length > 0 ? (
            <GravitreInspectorSection title="Result">
              <GravitreInspectorFields fields={result} />
            </GravitreInspectorSection>
          ) : null}
        </GravitreInspector>
      ) : null}
    </>
  )
}
