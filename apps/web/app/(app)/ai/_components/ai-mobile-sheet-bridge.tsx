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

import { useEffect, useState, type ReactNode } from "react"
import { History } from "lucide-react"
import { GravitreAIMobileSheet, type GravitreAIMobileSheetMode } from "@/components/gravitre/ai-mobile-sheet"
import { GravitreAIContextIndicator } from "@/components/gravitre/ai-context-indicator"
import { GravitreAIWorkCanvas } from "@/components/gravitre/ai-work-canvas"
import { TaskSidePanel } from "@/components/gravitre/assistant/task-side-panel"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import type { GravitreHelperPresence } from "@/lib/gravitre-ai-presence"
import { isApprovalPanelVisible } from "@/lib/gravitre-ai-runtime-state"
import { hasWorkArtifact, shouldRevealInspector } from "@/lib/gravitre-command-os"
import { AiMissionSpine, deriveMissionStages } from "./ai-mission-spine"
import { ChatBody, ChatToolItems, chatRuntimeState, useOrbHost, type ChatSurfaceProps } from "./chat-body"

export type GravitreAIMobileSheetBridgeProps = ChatSurfaceProps & {
  mode: GravitreAIMobileSheetMode
  presence: GravitreHelperPresence
  onModeChange: (mode: GravitreAIMobileSheetMode) => void
  onClose: () => void
  progressSteps?: string[] | null
  /** Conversation history drawer (the same list the full page shows). */
  historyPanel?: ReactNode
  onOpenHistory?: () => void
}

export function GravitreAIMobileSheetBridge({
  mode,
  presence,
  onModeChange,
  onClose,
  progressSteps,
  historyPanel,
  onOpenHistory,
  ...chat
}: GravitreAIMobileSheetBridgeProps) {
  // The voice screen fills the sheet, not the message box.
  const [orbHost, setOrbHost] = useOrbHost()
  const [mobileFocus, setMobileFocus] = useState<"conversation" | "work" | "inspect">("conversation")
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [progressOpen, setProgressOpen] = useState(false)
  const state = chatRuntimeState(chat)

  const showWork = hasWorkArtifact({ executionResult: chat.executionResult, pendingTask: chat.pendingTask })
  const showInspect = shouldRevealInspector({ progressSteps, pendingTask: chat.pendingTask })
  // The approve/reject card lives in the transcript; the overlay would cover it.
  const approvalVisible = isApprovalPanelVisible({ dialogueMode: chat.dialogueMode, pendingTask: chat.pendingTask })
  useEffect(() => {
    if (!approvalVisible) return
    const frame = requestAnimationFrame(() => {
      const thread = orbHost?.querySelector("[data-chat-scroll]")
      if (thread) thread.scrollTop = thread.scrollHeight
    })
    return () => cancelAnimationFrame(frame)
  }, [approvalVisible, chat.pendingTask, orbHost])
  useEffect(() => {
    // An approval is decided in the conversation, and a view with nothing left in it closes.
    setMobileFocus((focus) =>
      !approvalVisible && ((focus === "inspect" && showInspect) || (focus === "work" && showWork)) ? focus : "conversation",
    )
  }, [approvalVisible, showInspect, showWork])

  return (
    <GravitreAIMobileSheet
      mode={mode}
      presence={presence}
      onModeChange={onModeChange}
      onClose={onClose}
      title={chat.conversationTitle}
      titleAccessory={<GravitreAIContextIndicator />}
      onNewChat={chat.tools?.onNewChat}
      leadingAction={
        onOpenHistory ? (
          <button type="button" onClick={onOpenHistory} aria-label="Chat history" className="gc-ico -ml-2">
            <History aria-hidden />
          </button>
        ) : null
      }
      menu={
        <>
          {showInspect ? <DropdownMenuItem onSelect={() => setMobileFocus("inspect")}>Show the steps</DropdownMenuItem> : null}
          {showWork ? <DropdownMenuItem onSelect={() => setMobileFocus("work")}>Show the work</DropdownMenuItem> : null}
          {chat.messages.length ? (
            <DropdownMenuItem onSelect={() => setProgressOpen((open) => !open)}>
              {progressOpen ? "Hide request progress" : "Show request progress"}
            </DropdownMenuItem>
          ) : null}
          <ChatToolItems tools={chat.tools} state={state} onDetails={() => setDetailsOpen(true)} />
        </>
      }
    >
      {historyPanel}
      <div ref={setOrbHost} className="relative flex min-h-0 flex-1 flex-col">
        {progressOpen && chat.messages.length ? (
          <AiMissionSpine
            stages={deriveMissionStages({
              messages: chat.messages,
              runtimeState: state,
              progressSteps: progressSteps ?? null,
              pendingTask: chat.pendingTask,
              executionResult: chat.executionResult,
            })}
          />
        ) : null}
        <ChatBody
          {...chat}
          narrow
          orbHost={orbHost}
          inspectorSide="bottom"
          detailsOpen={detailsOpen}
          onDetailsOpenChange={setDetailsOpen}
          overlay={
            mobileFocus === "conversation" ? null : (
              <div className="absolute inset-0 z-10 overflow-y-auto border-t border-[color:var(--gc-line)] bg-[color:var(--gc-bg)] p-4">
                <button type="button" className="gc-btn" onClick={() => setMobileFocus("conversation")}>
                  Back to conversation
                </button>
                <div className="mt-3">
                  {mobileFocus === "inspect" ? (
                    <TaskSidePanel
                      conversationId={chat.conversationId}
                      progressSteps={progressSteps}
                      pendingTask={chat.pendingTask}
                      className="flex"
                    />
                  ) : (
                    <GravitreAIWorkCanvas executionResult={chat.executionResult} pendingTask={chat.pendingTask} />
                  )}
                </div>
              </div>
            )
          }
        />
      </div>
    </GravitreAIMobileSheet>
  )
}
