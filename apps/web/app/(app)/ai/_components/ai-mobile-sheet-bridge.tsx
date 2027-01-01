"use client"

/**
 * GravitreAIMobileSheetBridge — Phase 4 of the "Gravitre AI Agent
 * Workspace" redesign. `/ai`-specific glue between `AiWorkspace`'s real,
 * live `useChat` state and the generic `GravitreAIMobileSheet` shell.
 *
 * Mirrors `ai-workspace-float-bridge.tsx`'s exact pattern and rationale —
 * see that file's header for the full explanation of why this is safe:
 * this file owns NO conversation state of its own. Every value it renders
 * is a prop supplied by `AiWorkspace`, which is the ONE place `useChat()`
 * is called for `/ai`. That is the entire proof that the mobile sheet is
 * "the same conversation, not a lookalike" — there is structurally
 * nowhere in this file a second, independent conversation could come
 * from. See `__tests__/gravitre/ai-mobile-sheet-bridge.test.ts` for the
 * mutation-proof test (same technique as
 * `ai-workspace-float-bridge.test.ts`).
 *
 * `GravitreAIConversationTranscript` / `GravitreAIConversationComposer`
 * (the Phase 1 extraction) are reused unmodified, in the exact same
 * arrangement `GravitreAIFloatBridge` already uses — mobile has no
 * left/right panel real estate, so this bridge's scope matches Float's,
 * not Expanded/Fullscreen's.
 */

import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from "react"
import { History } from "lucide-react"
import type { ChatSurfaceVoiceProps } from "@/lib/voice-duplex-controls"
import { GravitreAIMobileSheet, type GravitreAIMobileSheetMode } from "@/components/gravitre/ai-mobile-sheet"
import { GravitreAIContextIndicator } from "@/components/gravitre/ai-context-indicator"
import { GravitreAIWorkCanvas } from "@/components/gravitre/ai-work-canvas"
import { hasWorkArtifact, shouldRevealInspector } from "@/lib/gravitre-command-os"
import { TaskSidePanel } from "@/components/gravitre/assistant/task-side-panel"
import {
  GravitreAIConversationComposer,
  GravitreAIConversationTranscript,
  type GravitreAIConversationTranscriptProps,
} from "@/components/gravitre/ai-conversation-core"
import type { UIMessage } from "ai"
import type { ChatExecutionResult, ChatPendingTask } from "@/components/gravitre/assistant/chat-execution-panel"
import type { GravitreHelperPresence } from "@/lib/gravitre-ai-presence"
import { GravitreAIRuntimeDetails } from "@/components/gravitre/ai-runtime-details"
import { deriveAiRuntimeState, isApprovalPanelVisible } from "@/lib/gravitre-ai-runtime-state"
import { AiStartingState } from "./ai-starting-state"
import { AiMissionSpine, deriveMissionStages } from "./ai-mission-spine"

export interface GravitreAIMobileSheetBridgeProps {
  mode: GravitreAIMobileSheetMode
  presence: GravitreHelperPresence
  onModeChange: (mode: GravitreAIMobileSheetMode) => void
  onClose: () => void

  // Transcript — same values AiWorkspace's inline transcript already uses.
  messages: UIMessage[]
  showWaiting?: boolean
  isStreaming?: boolean
  status: "ready" | "submitted" | "streaming" | "error"
  isBusy?: boolean
  agentStatusLabel?: string
  /** What the last answer was built from. Shown under it, as on the full page. */
  explainability?: GravitreAIConversationTranscriptProps["explainability"]
  contextExplanation?: GravitreAIConversationTranscriptProps["contextExplanation"]
  contextSources?: GravitreAIConversationTranscriptProps["contextSources"]
  dialogueMode?: string | null
  executionResult?: ChatExecutionResult | null
  pendingTask?: ChatPendingTask | null
  progressSteps?: string[] | null
  confirmExecuting?: boolean
  onConfirmExecution?: () => void
  onRejectExecution?: () => void
  onModifyExecution?: () => void
  canApprove?: boolean
  conversationId?: string | null
  conversationTitle?: string
  onRegenerate?: (assistantMessageId: string) => void
  assistantLabel?: string
  waitingLabel?: string
  canContinueAfterStop?: boolean
  onContinueAfterStop?: () => void

  // Composer — same values AiWorkspace's inline composer already uses.
  input: string
  onInputChange: (value: string) => void
  onSubmit: () => void
  canSubmit: boolean
  disabled?: boolean
  composerIsStreaming?: boolean
  onStop?: () => void
  voiceEntitled: boolean
  placeholder?: string
  inputRef?: RefObject<HTMLTextAreaElement | null>
  onKeyDown?: (event: KeyboardEvent<HTMLTextAreaElement>) => void
  /** Live voice-to-voice; previously omitted, leaving this surface voice-less. */
  voice?: ChatSurfaceVoiceProps

  children?: ReactNode
  /** Conversation history drawer (the same list the full page shows). */
  historyPanel?: ReactNode
  onOpenHistory?: () => void
}

export function GravitreAIMobileSheetBridge({
  mode,
  presence,
  onModeChange,
  onClose,
  messages,
  showWaiting,
  isStreaming,
  status,
  isBusy,
  agentStatusLabel,
  explainability,
  contextExplanation,
  contextSources,
  dialogueMode,
  executionResult,
  pendingTask,
  progressSteps,
  confirmExecuting,
  onConfirmExecution,
  onRejectExecution,
  onModifyExecution,
  canApprove,
  conversationId,
  conversationTitle,
  onRegenerate,
  assistantLabel,
  waitingLabel,
  canContinueAfterStop,
  onContinueAfterStop,
  input,
  onInputChange,
  onSubmit,
  canSubmit,
  disabled,
  composerIsStreaming,
  onStop,
  voiceEntitled,
  placeholder,
  inputRef,
  onKeyDown,
  voice,
  historyPanel,
  onOpenHistory,
}: GravitreAIMobileSheetBridgeProps) {
  const bodyRef = useRef<HTMLDivElement | null>(null)
  // State, not a ref: the drawer mounts its content after this component's first effects run.
  const [transcriptScroller, setTranscriptScroller] = useState<HTMLDivElement | null>(null)
  const [orbHost, setOrbHost] = useState<HTMLDivElement | null>(null)
  const [mobileFocus, setMobileFocus] = useState<"conversation" | "work" | "inspect">("conversation")
  useEffect(() => {
    setOrbHost(bodyRef.current)
  }, [])

  const showWork = hasWorkArtifact({ executionResult, pendingTask })
  const showInspect = shouldRevealInspector({ progressSteps, pendingTask })
  // The approve/reject card lives in the transcript; the overlay would cover it.
  const approvalVisible = isApprovalPanelVisible({ dialogueMode, pendingTask })
  useEffect(() => {
    if (!approvalVisible || !transcriptScroller) return
    const frame = requestAnimationFrame(() => {
      transcriptScroller.scrollTop = transcriptScroller.scrollHeight
    })
    return () => cancelAnimationFrame(frame)
  }, [approvalVisible, pendingTask, transcriptScroller])
  useEffect(() => {
    if (approvalVisible) setMobileFocus("conversation")
    else if (showInspect) setMobileFocus("inspect")
    else if (showWork) setMobileFocus("work")
    else setMobileFocus("conversation")
  }, [approvalVisible, showInspect, showWork])

  const runtimeState = deriveAiRuntimeState({
    status,
    isStreaming,
    isBusy,
    dialogueMode,
    pendingTask,
    executionResult,
    confirmExecuting,
    canApprove,
    canContinueAfterStop,
  })
  const missionStages = deriveMissionStages({
    messages,
    runtimeState,
    progressSteps: progressSteps ?? null,
    pendingTask,
    executionResult,
  })

  return (
    <GravitreAIMobileSheet
      mode={mode}
      presence={presence}
      onModeChange={onModeChange}
      onClose={onClose}
      titleAccessory={<GravitreAIContextIndicator className="mt-0.5" />}
      leadingAction={
        onOpenHistory ? (
          <button
            type="button"
            onClick={onOpenHistory}
            aria-label="Chat history"
            className="-ml-1 flex h-9 w-9 shrink-0 items-center justify-center rounded-md text-[color:var(--g-text-muted)] hover:bg-[color:var(--g-surface-1)] hover:text-foreground"
          >
            <History className="h-4 w-4" aria-hidden />
          </button>
        ) : null
      }
    >
      {historyPanel}
      {/* Positioned wrapper so the contained orb fills the sheet, not the composer. */}
      <div ref={bodyRef} className="relative flex min-h-0 flex-1 flex-col">
      <GravitreAIRuntimeDetails
        inspectorSide="bottom"
        conversationId={conversationId}
        messages={messages}
        executionResult={executionResult}
        pendingTask={pendingTask}
        state={runtimeState}
      />
      {messages.length === 0 ? null : <AiMissionSpine stages={missionStages} />}
      <div className="relative flex min-h-0 flex-1 flex-col">
      <div ref={setTranscriptScroller} className="min-h-0 flex-1 overflow-y-auto px-3 py-3">
        {messages.length === 0 && !showWaiting && !isStreaming ? (
          <AiStartingState onInputChange={onInputChange} inputRef={inputRef} />
        ) : null}
        <GravitreAIConversationTranscript
          routeKey="/ai"
          messages={messages}
          showWaiting={showWaiting}
          isStreaming={isStreaming}
          status={status}
          isBusy={isBusy}
          agentStatusLabel={agentStatusLabel}
          explainability={explainability}
          contextExplanation={contextExplanation}
          contextSources={contextSources}
          dialogueMode={dialogueMode}
          executionResult={executionResult}
          pendingTask={pendingTask}
          confirmExecuting={confirmExecuting}
          onConfirmExecution={onConfirmExecution}
          onRejectExecution={onRejectExecution}
          onModifyExecution={onModifyExecution}
          canApprove={canApprove}
          conversationId={conversationId}
          conversationTitle={conversationTitle}
          onRegenerate={onRegenerate}
          assistantLabel={assistantLabel}
          waitingLabel={waitingLabel}
          canContinueAfterStop={canContinueAfterStop}
          onContinueAfterStop={onContinueAfterStop}
        />
      </div>
      <div className="shrink-0 border-t border-divide p-2.5">
        <GravitreAIConversationComposer
          input={input}
          onInputChange={onInputChange}
          onSubmit={onSubmit}
          canSubmit={canSubmit}
          showSubmit
          disabled={disabled}
          isStreaming={composerIsStreaming}
          onStop={onStop}
          voiceEntitled={voiceEntitled}
          placeholder={placeholder}
          agentLabel={assistantLabel}
          activityLabel={agentStatusLabel}
          inputRef={inputRef}
          onKeyDown={onKeyDown}
          bordered={false}
          {...voice}
          voiceOrbVariant="contained"
          voiceOrbContainer={orbHost}
        />
      </div>
      {mobileFocus !== "conversation" ? (
        <div
          className="absolute inset-x-0 bottom-0 top-2 overflow-y-auto border-t border-divide bg-[color:var(--g-canvas)] p-4"
          style={{ boxShadow: "var(--g-shadow-elevated)" }}
        >
          <button
            type="button"
            className="text-xs text-[color:var(--g-text-muted)]"
            onClick={() => setMobileFocus("conversation")}
          >
            Back to conversation
          </button>
          {mobileFocus === "inspect" ? (
            <TaskSidePanel
              conversationId={conversationId}
              progressSteps={progressSteps}
              pendingTask={pendingTask}
              className="mt-3 flex"
            />
          ) : (
            <div className="mt-3">
              <GravitreAIWorkCanvas executionResult={executionResult} pendingTask={pendingTask} />
            </div>
          )}
        </div>
      ) : null}
      </div>
      </div>
    </GravitreAIMobileSheet>
  )
}
