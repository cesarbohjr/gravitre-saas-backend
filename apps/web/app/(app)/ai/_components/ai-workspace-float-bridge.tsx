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

import { useState } from "react"
import { GravitreFloatingWorkspace } from "@/components/gravitre/ai-floating-workspace"
import { GravitreAIContextIndicator } from "@/components/gravitre/ai-context-indicator"
import { useOptionalGravitreAIWorkspace } from "@/components/gravitre/ai-workspace-provider"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import type { GravitreHelperPresence } from "@/lib/gravitre-ai-presence"
import { toLegacyPresentationMode } from "@/lib/gravitre-ai-presentation"
import { ChatBody, ChatToolItems, chatRuntimeState, useOrbHost, type ChatSurfaceProps } from "./chat-body"

export type GravitreAIFloatBridgeProps = ChatSurfaceProps & {
  presence: GravitreHelperPresence
  onClose: () => void
  onExpand?: () => void
  onEnterFullscreen?: () => void
}

export function GravitreAIFloatBridge({
  presence,
  onClose,
  onExpand,
  onEnterFullscreen,
  ...chat
}: GravitreAIFloatBridgeProps) {
  // The voice screen fills this window, not the message box.
  const [orbHost, setOrbHost] = useOrbHost()
  const [detailsOpen, setDetailsOpen] = useState(false)
  const state = chatRuntimeState(chat)

  // Window mode is presentation state owned by the provider; AiWorkspace routes
  // every non-expanded/fullscreen mode here, so compact / floating / docked are
  // resolved in this bridge without touching the conversation props.
  const workspace = useOptionalGravitreAIWorkspace()
  const windowMode = workspace ? toLegacyPresentationMode(workspace.presentationMode) : "float"
  const choose = workspace?.choosePresentationMode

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
      title={chat.conversationTitle}
      titleAccessory={<GravitreAIContextIndicator />}
      onNewChat={chat.tools?.onNewChat}
      menu={
        <>
          {chat.tools?.onOpenHistory ? (
            <DropdownMenuItem onSelect={chat.tools.onOpenHistory}>Show conversation history</DropdownMenuItem>
          ) : null}
          <ChatToolItems tools={chat.tools} state={state} onDetails={() => setDetailsOpen(true)} />
        </>
      }
    >
      <div ref={setOrbHost} className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
        <ChatBody {...chat} narrow orbHost={orbHost} detailsOpen={detailsOpen} onDetailsOpenChange={setDetailsOpen} />
      </div>
    </GravitreFloatingWorkspace>
  )
}
