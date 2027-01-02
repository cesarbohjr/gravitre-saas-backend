"use client"

/**
 * GravitreAIWorkspaceShellBridge — Phase 3 of the "Gravitre AI Agent
 * Workspace" redesign. `/ai`-specific glue between `AiWorkspace`'s real,
 * live `useChat`/conversation-sidebar/task-panel/live-activity state and
 * the generic `GravitreAIWorkspaceShell` (Expanded/Fullscreen).
 *
 * Mirrors `ai-workspace-float-bridge.tsx`'s exact pattern and rationale —
 * see that file's header for the full explanation of why this is safe:
 * this file owns NO conversation, sidebar, or task-panel state of its own.
 * Every value it renders is a prop supplied by `AiWorkspace`, which is the
 * one place all of that state (`useChat`, `conversations` SWR list,
 * `researchProgressSteps`, `advisorBrief`, etc.) is actually computed.
 * `GravitreAILeftPanel` / `GravitreAIConversationTranscript` /
 * `GravitreAIConversationComposer` / `GravitreAIRightPanel` are reused
 * unmodified — this is a new *arrangement* of them, not a fork.
 *
 * See `__tests__/gravitre/ai-workspace-shell-bridge.test.ts` for the
 * mutation-proof test pinning down that this forwards the exact same
 * `messages` array / `onSubmit` identity Float's bridge does, and that
 * `GravitreAILeftPanel` receives the exact same `conversations` reference
 * — i.e. Expanded/Fullscreen render the SAME conversation and the SAME
 * conversation-sidebar data as Float/`/ai`, not a lookalike copy.
 */

import { useState } from "react"
import { GravitreAIWorkspaceShell, type GravitreAIWorkspaceShellMode } from "@/components/gravitre/ai-workspace-shell"
import { GravitreAILeftPanel, type GravitreAILeftPanelProps } from "@/components/gravitre/ai-left-panel"
import { GravitreAIContextIndicator } from "@/components/gravitre/ai-context-indicator"
import { GravitreAIRightPanel, type GravitreAIRightPanelProps } from "@/components/gravitre/ai-right-panel"
import { GravitreAIWorkCanvas } from "@/components/gravitre/ai-work-canvas"
import { GravitreAICompositionSwitch } from "@/components/gravitre/ai-composition-switch"
import { useOptionalGravitreAIWorkspace } from "@/components/gravitre/ai-workspace-provider"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import { useCompositionPreference } from "@/hooks/use-composition-preference"
import { resolveWorkspaceComposition, writeCompositionPreference } from "@/lib/gravitre-ai-composition"
import type { GravitreHelperPresence } from "@/lib/gravitre-ai-presence"
import { isApprovalPanelVisible } from "@/lib/gravitre-ai-runtime-state"
import { hasWorkArtifact, shouldRevealInspector } from "@/lib/gravitre-command-os"
import { AiMissionSpine, deriveMissionStages } from "./ai-mission-spine"
import { ChatBody, ChatToolItems, chatRuntimeState, useOrbHost, type ChatSurfaceProps } from "./chat-body"

export type GravitreAIWorkspaceShellBridgeProps = ChatSurfaceProps & {
  mode: GravitreAIWorkspaceShellMode
  presence: GravitreHelperPresence
  onMinimizeToFloat: () => void
  onEnterFullscreen: () => void
  onExitFullscreen: () => void
  onClose: () => void

  // Left panel (GravitreAILeftPanel = ConversationSidebar reused as-is).
  leftPanelProps: GravitreAILeftPanelProps
  leftCollapsed: boolean
  onToggleLeft: () => void

  // Right panel (GravitreAIRightPanel = TaskSidePanel + LiveActivityRail toggle).
  rightPanelProps: Omit<GravitreAIRightPanelProps, "liveActivityOpen" | "onToggleLiveActivity">
  rightCollapsed: boolean
  onToggleRight: () => void
  liveActivityOpen: boolean
  onToggleLiveActivity: () => void
}

export function GravitreAIWorkspaceShellBridge({
  mode,
  presence,
  onMinimizeToFloat,
  onEnterFullscreen,
  onExitFullscreen,
  onClose,
  leftPanelProps,
  leftCollapsed,
  onToggleLeft,
  rightPanelProps,
  rightCollapsed,
  onToggleRight,
  liveActivityOpen,
  onToggleLiveActivity,
  ...chat
}: GravitreAIWorkspaceShellBridgeProps) {
  const [orbHost, setOrbHost] = useOrbHost()
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [progressOpen, setProgressOpen] = useState(false)
  const state = chatRuntimeState(chat)
  const { messages, executionResult, pendingTask, dialogueMode } = chat

  const inspectorAvailable = shouldRevealInspector({
    progressSteps: rightPanelProps.progressSteps ?? null,
    pendingTask: rightPanelProps.pendingTask ?? null,
  })
  const workspace = useOptionalGravitreAIWorkspace()
  const composition = resolveWorkspaceComposition({
    preferred: useCompositionPreference(),
    hasWork: hasWorkArtifact({ executionResult, pendingTask, hostedFiles: rightPanelProps.hostedFiles ?? null }),
    approvalVisible: isApprovalPanelVisible({ dialogueMode, pendingTask }),
  })
  const showLiveActivity = () => {
    onToggleLiveActivity()
    if (!liveActivityOpen && rightCollapsed) onToggleRight()
  }

  return (
    <GravitreAIWorkspaceShell
      mode={mode}
      presence={presence}
      leftCollapsed={leftCollapsed}
      onToggleLeft={onToggleLeft}
      rightCollapsed={rightCollapsed || !(inspectorAvailable || liveActivityOpen)}
      onToggleRight={onToggleRight}
      inspectorAvailable={inspectorAvailable}
      onMinimizeToFloat={onMinimizeToFloat}
      onEnterFullscreen={onEnterFullscreen}
      onExitFullscreen={onExitFullscreen}
      onClose={onClose}
      onDock={workspace ? () => workspace.choosePresentationMode("docked") : undefined}
      title={chat.conversationTitle}
      titleAccessory={<GravitreAIContextIndicator />}
      onNewChat={chat.tools?.onNewChat}
      menu={
        <>
          <GravitreAICompositionSwitch resolved={composition} onChange={writeCompositionPreference} />
          <DropdownMenuItem onSelect={showLiveActivity}>
            {liveActivityOpen ? "Hide live activity" : "Show live activity"}
          </DropdownMenuItem>
          {messages.length ? (
            <DropdownMenuItem onSelect={() => setProgressOpen((open) => !open)}>
              {progressOpen ? "Hide request progress" : "Show request progress"}
            </DropdownMenuItem>
          ) : null}
          <ChatToolItems tools={chat.tools} state={state} onDetails={() => setDetailsOpen(true)} />
        </>
      }
      leftPanel={<GravitreAILeftPanel {...leftPanelProps} />}
      rightPanel={
        <GravitreAIRightPanel
          {...rightPanelProps}
          liveActivityOpen={liveActivityOpen}
          onToggleLiveActivity={onToggleLiveActivity}
        />
      }
    >
      <div ref={setOrbHost} className="relative flex min-h-0 flex-1 flex-col">
        <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
          {progressOpen && messages.length ? (
            <AiMissionSpine
              stages={deriveMissionStages({
                messages,
                runtimeState: state,
                progressSteps: rightPanelProps.progressSteps ?? null,
                pendingTask,
                executionResult,
                hostedFiles: rightPanelProps.hostedFiles ?? null,
              })}
            />
          ) : null}
          <ChatBody
            {...chat}
            orbHost={orbHost}
            detailsOpen={detailsOpen}
            onDetailsOpenChange={setDetailsOpen}
            composition={composition.composition}
            canvas={<GravitreAIWorkCanvas executionResult={executionResult} pendingTask={pendingTask} />}
          />
        </div>
      </div>
    </GravitreAIWorkspaceShell>
  )
}
