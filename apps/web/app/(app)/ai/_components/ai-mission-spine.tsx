"use client"

import type { UIMessage } from "ai"
import { Ban, Check, Circle, Clock, Hand, Loader2, Minus, PackageCheck, X, type LucideIcon } from "lucide-react"
import type { ChatExecutionResult, ChatPendingTask } from "@/components/gravitre/assistant/chat-execution-panel"
import type { HostedFileRef } from "@/components/gravitre/assistant/file-reference-chip"
import type { AiRuntimeState } from "@/lib/gravitre-ai-runtime-state"
import { cn } from "@/lib/utils"

export type MissionStageId = "objective" | "plan" | "work" | "artifact" | "approval" | "result"
export type MissionStageState =
  | "complete"
  | "active"
  | "waiting"
  | "pending"
  | "blocked"
  | "approval"
  | "available"
  | "failed"
  | "not_needed"

export type MissionStage = {
  id: MissionStageId
  label: string
  state: MissionStageState
  detail: string
}

export const MISSION_STAGE_ORDER: Array<{ id: MissionStageId; label: string; explain: string }> = [
  { id: "objective", label: "Objective", explain: "You state the outcome you want." },
  { id: "plan", label: "Plan", explain: "Gravitre proposes the steps and the tools it will use." },
  { id: "work", label: "Work", explain: "Agents execute through your connected systems." },
  { id: "artifact", label: "Artifact", explain: "Files, records and reports you can open." },
  { id: "approval", label: "Approval", explain: "Changes to your systems wait for your decision." },
  { id: "result", label: "Result", explain: "What happened, with the evidence behind it." },
]

function textOf(message: UIMessage | undefined): string | null {
  if (!message) return null
  const text = (message.parts ?? [])
    .map((part) => (part && typeof part === "object" && "text" in part && typeof part.text === "string" ? part.text : ""))
    .join(" ")
    .trim()
  return text || null
}

/**
 * Where the current request stands, derived only from the live conversation,
 * runtime state, task, progress and result props. A stage with no signal stays
 * "not started" — nothing is inferred or filled in.
 */
export function deriveMissionStages(input: {
  messages: UIMessage[]
  runtimeState: AiRuntimeState
  progressSteps?: string[] | null
  pendingTask?: ChatPendingTask | null
  executionResult?: ChatExecutionResult | null
  hostedFiles?: HostedFileRef[] | null
}): MissionStage[] {
  const { messages, runtimeState, progressSteps, pendingTask, executionResult, hostedFiles } = input
  const lastUserIndex = messages.map((message) => message.role).lastIndexOf("user")
  const objective = lastUserIndex >= 0 ? textOf(messages[lastUserIndex]) : null
  const turnReplied = messages.slice(lastUserIndex + 1).some((message) => message.role === "assistant" && textOf(message))
  const planSteps = progressSteps?.length ?? pendingTask?.params?.steps?.length ?? pendingTask?.params?.total_steps ?? 0
  const artifactCount = (hostedFiles?.length ?? 0) + (executionResult?.artifacts?.length ?? 0)

  const waitingFirstResponse = runtimeState === "generating" && !turnReplied && !pendingTask
  const executing = runtimeState === "generating" && !waitingFirstResponse
  const streaming = runtimeState === "streaming"
  const working = streaming || runtimeState === "generating"
  const approvalOpen = runtimeState === "needs_approval" || runtimeState === "blocked"
  const failed = runtimeState === "failed" || (executionResult?.success === false && runtimeState !== "uncertain" && runtimeState !== "verifying")
  const partial = runtimeState === "partial"
  const unconfirmed = runtimeState === "verifying" || runtimeState === "uncertain"
  const cancelled = runtimeState === "cancelled"
  const delivered = executionResult?.success === true && runtimeState === "completed"
  const pendingStatus = String(pendingTask?.status || "").toLowerCase()
  const approvalWasRequired = pendingTask?.params?.requires_approval === true
  const approvalResolved =
    approvalWasRequired &&
    ["executed", "completed", "verified", "failed", "cancelled", "rejected", "declined"].includes(pendingStatus)

  const stages: Record<MissionStageId, Omit<MissionStage, "id" | "label">> = {
    objective: objective ? { state: "complete", detail: objective } : { state: "pending", detail: "Waiting for your request" },
    plan:
      planSteps > 0
        ? {
            state: working && !turnReplied ? "active" : "complete",
            detail: `${planSteps} step${planSteps === 1 ? "" : "s"}`,
          }
        : turnReplied
          ? // A direct answer never needed a plan; "pending" beside a completed
            // Work stage read as a skipped step.
            { state: "not_needed", detail: "Answered directly" }
          : { state: "pending", detail: "No plan reported" },
    work: failed
      ? { state: "failed", detail: "Stopped with an error" }
      : partial
        ? { state: "blocked", detail: "Stopped before finishing" }
        : waitingFirstResponse
          ? { state: "waiting", detail: "Sent — waiting for the first response" }
          : executing
            ? { state: "active", detail: "Executing" }
            : streaming
              ? { state: "active", detail: "Responding" }
              : turnReplied || delivered
                ? { state: "complete", detail: "Replied" }
                : { state: "pending", detail: "Not started" },
    artifact:
      artifactCount > 0
        ? { state: "available", detail: `${artifactCount} output${artifactCount === 1 ? "" : "s"} ready` }
        : { state: "pending", detail: "None yet" },
    approval:
      runtimeState === "needs_approval"
        ? { state: "approval", detail: "Waiting for your decision" }
        : runtimeState === "blocked"
          ? { state: "blocked", detail: "Queued for an approver" }
          : approvalResolved
            ? { state: "complete", detail: "Resolved" }
            : { state: "not_needed", detail: "Not requested" },
    result: unconfirmed
      ? { state: runtimeState === "uncertain" ? "blocked" : "waiting", detail: runtimeState === "uncertain" ? "Outcome unconfirmed" : "Checking the result" }
      : cancelled
        ? { state: "blocked", detail: "Cancelled" }
      : failed
      ? { state: "failed", detail: "Did not complete" }
      : partial
        ? { state: "blocked", detail: "Partly completed" }
        : approvalOpen
          ? { state: "waiting", detail: "After the approval" }
          : delivered
            ? { state: "available", detail: executionResult?.title?.trim() || "Delivered" }
            : working
              ? { state: "waiting", detail: "In progress" }
              : turnReplied && (runtimeState === "completed" || runtimeState === "idle")
                ? { state: "available", detail: "Answer ready" }
                : { state: "pending", detail: "Not yet" },
  }

  return MISSION_STAGE_ORDER.map((stage) => ({ id: stage.id, label: stage.label, ...stages[stage.id] }))
}

type Tone = "green" | "amber" | "red" | "ink" | "quiet"

const STATE_UI: Record<MissionStageState, { label: string; icon: LucideIcon; tone: Tone; spin?: boolean }> = {
  complete: { label: "Complete", icon: Check, tone: "ink" },
  active: { label: "Active", icon: Loader2, tone: "green", spin: true },
  waiting: { label: "Waiting", icon: Clock, tone: "quiet" },
  pending: { label: "Not started", icon: Circle, tone: "quiet" },
  blocked: { label: "Blocked", icon: Ban, tone: "amber" },
  approval: { label: "Approval required", icon: Hand, tone: "amber" },
  available: { label: "Result available", icon: PackageCheck, tone: "green" },
  failed: { label: "Failed", icon: X, tone: "red" },
  not_needed: { label: "Not needed", icon: Minus, tone: "quiet" },
}

/** Tone of the focus card at the top of the rail. */
const FOCUS_TONE: Partial<Record<MissionStageState, "red" | "amber" | "green">> = {
  failed: "red",
  approval: "amber",
  blocked: "amber",
  active: "green",
  available: "green",
}

function StageMarker({ state, size }: { state: MissionStageState; size: "sm" | "md" }) {
  const ui = STATE_UI[state]
  const Icon = ui.icon
  return (
    <span
      aria-hidden
      data-mission-marker={state}
      data-state={state}
      className={cn("gvc-marker", size === "md" ? "size-5" : "size-3.5")}
    >
      <Icon
        className={cn(size === "md" ? "size-[11px]" : "size-2", ui.spin && "animate-spin motion-reduce:animate-none")}
        strokeWidth={2.75}
      />
    </span>
  )
}

/** Vertical mission rail beside the work (desktop); a compact stage strip on narrow widths. */
export function AiMissionSpine({ stages, className }: { stages: MissionStage[]; className?: string }) {
  const focus = stages.find((stage) => ["approval", "blocked", "failed", "active", "waiting"].includes(stage.state))
  const done = stages.filter((stage) => stage.state === "complete" || stage.state === "available").length
  return (
    <>
      <ol
        aria-label="Request progress"
        data-gravitre-ai-mission=""
        className={cn(
          "flex shrink-0 items-center gap-3 overflow-x-auto border-b border-[color:var(--gvc-border)] bg-[color:var(--gvc-pane)] px-3 py-2 lg:hidden",
          className,
        )}
      >
        {stages.map((stage) => (
          <li key={stage.id} data-mission-stage={stage.id} data-state={stage.state} className="flex shrink-0 items-center gap-1.5 text-[11.5px]">
            <StageMarker state={stage.state} size="sm" />
            <span
              className={cn(
                stage.state === "pending" || stage.state === "not_needed"
                  ? "text-[color:var(--gvc-muted)]"
                  : "font-medium text-[color:var(--gvc-ink)]",
              )}
            >
              {stage.label}
            </span>
            <span className="sr-only">: {STATE_UI[stage.state].label}</span>
          </li>
        ))}
      </ol>
      <aside
        aria-label="Request progress"
        data-gravitre-ai-mission-rail=""
        className="gvc-rail hidden w-[260px] shrink-0 flex-col overflow-y-auto lg:flex"
      >
        <div className="flex items-center justify-between px-4 pt-4">
          <span className="gvc-eyebrow">This request</span>
          <span className="text-[11.5px] tabular-nums text-[color:var(--gvc-muted)]">
            {done} of {stages.length}
          </span>
        </div>
        {focus ? (
          <p className="gvc-rail-focus" data-tone={FOCUS_TONE[focus.state]} aria-live="polite">
            <strong>
              {STATE_UI[focus.state].label} · {focus.label}
            </strong>
            {focus.detail}
          </p>
        ) : null}
        <ol className="relative flex flex-col px-4 pb-4 pt-3">
          {stages.map((stage, index) => {
            const ui = STATE_UI[stage.state]
            const quiet = stage.state === "pending" || stage.state === "not_needed" || stage.state === "waiting"
            return (
              <li key={stage.id} data-mission-stage={stage.id} data-state={stage.state} className="relative flex gap-3 pb-5 last:pb-0">
                {index < stages.length - 1 ? (
                  <span
                    aria-hidden
                    className="gvc-rail-line left-[9.25px] top-[24px] h-[calc(100%-26px)]"
                    data-done={stage.state === "complete" ? "true" : undefined}
                  />
                ) : null}
                <StageMarker state={stage.state} size="md" />
                <div className="min-w-0 flex-1">
                  <p className="flex items-center justify-between gap-2">
                    <span className="gvc-stage-title" data-quiet={quiet ? "true" : undefined}>
                      {stage.label}
                    </span>
                    <span className="gvc-stage-tag" data-tone={ui.tone}>
                      {ui.label}
                    </span>
                  </p>
                  <p
                    className={cn(
                      "gvc-stage-detail mt-0.5",
                      stage.id === "objective" ? "line-clamp-4 text-[color:var(--gvc-ink-2)]" : "line-clamp-2",
                    )}
                  >
                    {stage.detail}
                  </p>
                </div>
              </li>
            )
          })}
        </ol>
      </aside>
    </>
  )
}
