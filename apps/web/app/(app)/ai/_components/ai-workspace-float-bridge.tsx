"use client"

/**
 * GravitreAIFloatBridge — Phase 2 of the "Gravitre AI Agent Workspace"
 * redesign. `/ai`-specific glue between `AiWorkspace`'s real, live
 * `useChat` state and the generic `GravitreFloatingWorkspace` shell.
 *
 * See docs/delivery/ai-agent-floating-workspace-architecture-2026-09-07.md
 * Part C6 phase row 2, and the file-level comment in
 * `apps/web/components/gravitre/ai-helper.tsx` for the full rationale of why
 * Float, in this phase, is reached via `/ai` rather than a hoisted
 * cross-route `useChat` instance.
 *
 * THIS FILE OWNS NO CONVERSATION STATE OF ITS OWN — it has no `useChat`
 * call, no local message array, nothing. Every value it renders is passed
 * in as a prop by `AiWorkspace`, which is the ONE place `useChat()` is
 * called for `/ai`. That is the entire proof that Float is "the same
 * conversation, not a lookalike": there is structurally nowhere in this
 * file a second, independent conversation could come from. See
 * `apps/web/__tests__/gravitre/ai-workspace-float-bridge.test.ts` for the
 * mutation-proof test — it asserts this bridge forwards the exact same
 * `messages` array reference and the exact same `onSubmit` function
 * identity it was given, so it would fail if a future edit accidentally
 * wired Float to a second mock/instance instead of forwarding through.
 *
 * `GravitreAIConversationTranscript` / `GravitreAIConversationComposer`
 * (the Phase 1 extraction) are reused unmodified — this is a new, smaller
 * *arrangement* of them (no landing page, no research panels, no task side
 * panel, no conversation sidebar — Float is deliberately just the
 * conversation, per the architecture doc's Float-mode scope), not a fork.
 */

import type { KeyboardEvent, ReactNode, RefObject } from "react"
import { useEffect, useRef, useState } from "react"
import type { ChatSurfaceVoiceProps } from "@/lib/voice-duplex-controls"
import { GravitreFloatingWorkspace } from "@/components/gravitre/ai-floating-workspace"
import { GravitreAIContextIndicator } from "@/components/gravitre/ai-context-indicator"
import {
  GravitreAIConversationComposer,
  GravitreAIConversationTranscript,
  type GravitreAIConversationTranscriptProps,
} from "@/components/gravitre/ai-conversation-core"
import type { UIMessage } from "ai"
import type { ChatExecutionResult, ChatPendingTask } from "@/components/gravitre/assistant/chat-execution-panel"
import type { GravitreHelperPresence } from "@/lib/gravitre-ai-presence"
import { floatContentTiers, useElementWidth } from "@/hooks/use-element-width"
import { cn } from "@/lib/utils"
import { useOptionalGravitreAIWorkspace } from "@/components/gravitre/ai-workspace-provider"
import { GravitreAIRuntimeDetails } from "@/components/gravitre/ai-runtime-details"
import { toLegacyPresentationMode } from "@/lib/gravitre-ai-presentation"
import { deriveAiRuntimeState } from "@/lib/gravitre-ai-runtime-state"
import { AiCompactStart } from "./ai-starting-state"

export interface GravitreAIFloatBridgeProps {
  presence: GravitreHelperPresence
  onClose: () => void
  /** Phase 3: transitions to Expanded mode. Omitted → no Expand control
   * renders (see `GravitreFloatingWorkspace`'s `onExpand` prop). */
  onExpand?: () => void
  /** Straight to Fullscreen from the windowed shell. */
  onEnterFullscreen?: () => void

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
  /** Live voice-to-voice. Omitted here originally, which is why the float window
   * silently fell back to batch Web Speech with no orb. */
  voice?: ChatSurfaceVoiceProps

  children?: ReactNode
}

export function GravitreAIFloatBridge({
  presence,
  onClose,
  onExpand,
  onEnterFullscreen,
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
}: GravitreAIFloatBridgeProps) {
  const bodyRef = useRef<HTMLDivElement | null>(null)
  const width = useElementWidth(bodyRef)
  const tier = floatContentTiers(width)
  // The orb is portaled into this body so it fills the float window rather than
  // the composer strip. State, not the ref, because the composer has to re-render
  // once the node exists.
  const [orbHost, setOrbHost] = useState<HTMLDivElement | null>(null)
  useEffect(() => {
    setOrbHost(bodyRef.current)
  }, [])

  // Window mode is presentation state owned by the provider; AiWorkspace routes
  // every non-expanded/fullscreen mode here, so compact / floating / docked are
  // resolved in this bridge without touching the conversation props below.
  const workspace = useOptionalGravitreAIWorkspace()
  const windowMode = workspace ? toLegacyPresentationMode(workspace.presentationMode) : "float"
  const choose = workspace?.choosePresentationMode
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

  return (
    <GravitreFloatingWorkspace
      presence={presence}
      onClose={onClose}
      onExpand={onExpand}
      onEnterFullscreen={onEnterFullscreen}
      placement={windowMode === "docked" ? "docked" : "window"}
      variant={windowMode === "floating" ? "floating" : "compact"}
      onDock={choose ? () => choose("docked") : undefined}
      onUndock={choose ? () => choose("floating") : undefined}
      titleAccessory={<GravitreAIContextIndicator className="mt-0.5" />}
    >
      <GravitreAIRuntimeDetails
        state={runtimeState}
        conversationId={conversationId}
        messages={messages}
        executionResult={executionResult}
        pendingTask={pendingTask}
      />
      <div
        ref={bodyRef}
        className="relative flex min-h-0 flex-1 flex-col overflow-hidden"
        data-float-content-tier={tier}
      >
        <div
          className={cn(
            "min-h-0 flex-1 overflow-y-auto",
            tier === "small" ? "px-2.5 py-2.5" : "px-3 py-3",
          )}
        >
          {messages.length === 0 && !showWaiting ? (
            <AiCompactStart onInputChange={onInputChange} inputRef={inputRef} />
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
        <div
          className={cn(
            "shrink-0 border-t border-divide",
            tier === "small" ? "p-2" : "p-2.5",
            tier === "large" && "shadow-[inset_0_1px_0_0_color-mix(in_oklab,var(--g-text-muted)_8%,transparent)]",
          )}
        >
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
      </div>
    </GravitreFloatingWorkspace>
  )
}
