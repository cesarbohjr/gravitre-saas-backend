"use client"

/**
 * GravitreAIWorkspaceShell — Phase 3 of the "Gravitre AI Agent Workspace"
 * redesign. The Expanded/Fullscreen window shell.
 *
 * See docs/delivery/ai-agent-floating-workspace-architecture-2026-09-07.md
 * Part C6 phase row 3 ("Expanded/Fullscreen shell"), and the Phase 0
 * prototype's `GravitreAIWorkspaceShell` (`apps/web/app/dev/
 * ai-workspace-preview/_components/ai-workspace-prototype.tsx`), whose
 * visual/structural chrome (inset-based Expanded sizing, header layout,
 * "Collapse to float"/"Exit fullscreen" affordance) this reuses, wired to
 * real state instead of mock state.
 *
 * Like `GravitreFloatingWorkspace` (Phase 2), this component is "dumb": it
 * owns window chrome, panel collapse toggles, focus-trap wiring, and the
 * Escape key — not conversation state. See
 * `apps/web/app/(app)/ai/_components/ai-workspace-shell-bridge.tsx` for the only
 * current caller, which supplies the real Left/Center/Right content.
 *
 * Accessibility (B9):
 *  - Both sizes cover the page: Expanded is the approved design's centred window
 *    over a scrim, Fullscreen fills the screen. So both are `role="dialog"`
 *    `aria-modal="true"` with a real focus trap (`useFocusTrap`).
 *  - Escape steps down one size: Fullscreen → Expanded, Expanded → the launcher.
 *    The conversation is kept either way. Clicking the scrim does the same as
 *    Escape in Expanded.
 *  - Reduced motion: `useMotionPrefs()` (`lib/animations.ts`) — the exact
 *    hook the architecture doc's B9 cites as already used by
 *    `conversation-sidebar.tsx`/`gravitre-chat-avatar.tsx`. Not reinvented.
 *
 * Portal-rendered to `document.body`, same reasoning as
 * `GravitreFloatingWorkspace`.
 */

import { useEffect, useRef, type ReactNode } from "react"
import { createPortal } from "react-dom"
import { motion } from "framer-motion"
import { ChatWindowControls, ChatWindowHeader } from "@/components/gravitre/chat-window-controls"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import { cn } from "@/lib/utils"
import { MOTION } from "@/lib/design-system"
import { GRAVITRE_AI_WORKSPACE_LAYOUT_ID } from "@/lib/gravitre-ai-presentation"
import { useMotionPrefs } from "@/lib/animations"
import { useFocusTrap } from "@/hooks/use-focus-trap"
import type { GravitreHelperPresence } from "@/lib/gravitre-ai-presence"

export type GravitreAIWorkspaceShellMode = "expanded" | "fullscreen"

export interface GravitreAIWorkspaceShellProps {
  mode: GravitreAIWorkspaceShellMode
  presence: GravitreHelperPresence
  leftPanel: ReactNode
  rightPanel: ReactNode
  leftCollapsed: boolean
  onToggleLeft: () => void
  rightCollapsed: boolean
  onToggleRight: () => void
  /** When false, Inspect control stays hidden (no empty inspector). */
  inspectorAvailable?: boolean
  /** Collapses back down to the Float window (still open, smaller). */
  onMinimizeToFloat: () => void
  /** Enters Fullscreen. Only meaningful/rendered when `mode === "expanded"`. */
  onEnterFullscreen: () => void
  /** Exits Fullscreen back to Expanded. Also fired by Escape. Only
   * meaningful/rendered when `mode === "fullscreen"`. */
  onExitFullscreen: () => void
  /** Fully closes the floating workspace back down to the Helper bubble. */
  onClose: () => void
  /** Docks to the right edge (Expanded only; the manifest decides visibility). */
  onDock?: () => void
  title?: string | null
  titleAccessory?: ReactNode
  onNewChat?: () => void
  /** More of what this window offers, as menu items. */
  menu?: ReactNode
  children: ReactNode
}

export function GravitreAIWorkspaceShell({
  mode,
  presence,
  leftPanel,
  rightPanel,
  leftCollapsed,
  onToggleLeft,
  rightCollapsed,
  onToggleRight,
  inspectorAvailable = true,
  onMinimizeToFloat,
  onEnterFullscreen,
  onExitFullscreen,
  onClose,
  onDock,
  title,
  titleAccessory,
  onNewChat,
  menu,
  children,
}: GravitreAIWorkspaceShellProps) {
  const isFullscreen = mode === "fullscreen"
  const containerRef = useRef<HTMLDivElement | null>(null)
  const { reduced: reduceMotion } = useMotionPrefs()

  // Land in the composer, not on the first tab.
  useFocusTrap(containerRef, true, "textarea:not([disabled])")

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return // A pop-up inside it took this one.
      event.preventDefault()
      if (isFullscreen) onExitFullscreen()
      else onClose()
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [isFullscreen, onExitFullscreen, onClose])

  if (typeof document === "undefined") return null

  return createPortal(
    <div className="gc contents">
    {isFullscreen ? null : <div className="gc-scrim" onClick={onClose} aria-hidden data-gravitre-ai-scrim="" />}
    <motion.div
      ref={containerRef}
      layoutId={reduceMotion ? undefined : GRAVITRE_AI_WORKSPACE_LAYOUT_ID}
      tabIndex={-1}
      initial={reduceMotion ? false : { opacity: 0, scale: 0.98 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={reduceMotion ? { opacity: 0 } : { opacity: 0, scale: 0.98 }}
      transition={{ duration: reduceMotion ? 0 : MOTION.major, ease: [0.22, 1, 0.36, 1] }}
      className={cn(
        "gc gc-win pointer-events-auto fixed z-[85] focus:outline-none",
        isFullscreen ? "inset-0" : "gc-modal inset-x-3 inset-y-6 mx-auto max-w-[960px] md:inset-y-10",
      )}
      data-gravitre-ai-shell=""
      data-gravitre-ai-shell-mode={mode}
      data-gravitre-workspace-layout-id={reduceMotion ? "reduced-motion" : GRAVITRE_AI_WORKSPACE_LAYOUT_ID}
      role="dialog"
      aria-modal
      aria-label="Gravitre chat"
    >
      <ChatWindowHeader
        title={title}
        presence={presence}
        accessory={titleAccessory}
        controls={
          <ChatWindowControls
            surface={isFullscreen ? "fullscreen" : "expanded"}
            onNewChat={onNewChat}
            handlers={{
              fullscreen: onEnterFullscreen,
              exitFullscreen: onExitFullscreen,
              collapseToFloat: onMinimizeToFloat,
              minimizeToHelper: onClose,
              dock: onDock,
            }}
            menu={
              <>
                <DropdownMenuItem onSelect={onToggleLeft}>
                  {leftCollapsed ? "Show conversation history" : "Hide conversation history"}
                </DropdownMenuItem>
                {inspectorAvailable ? (
                  <DropdownMenuItem onSelect={onToggleRight}>
                    {rightCollapsed ? "Show inspector" : "Hide inspector"}
                  </DropdownMenuItem>
                ) : null}
                {menu}
              </>
            }
          />
        }
      />
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/*
          GravitreAILeftPanel (= ConversationSidebar reused as-is, per B2)
          manages its OWN collapsed width via its `isOpen` prop (the caller
          — ai-workspace-shell-bridge.tsx — wires `isOpen={!leftCollapsed}`)
          — it already animates width/opacity/border on that prop, so this
          shell deliberately does NOT wrap it in a second
          mount/unmount-driven collapse container; that would just replace
          ConversationSidebar's own transition with an abrupt unmount.
        */}
        {leftPanel}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">{children}</div>
        {/*
          GravitreAIRightPanel is new (Phase 3) and has no pre-existing
          collapse contract to preserve, so a simple mount/unmount collapse
          is the right amount of engineering here.
        */}
        {!rightCollapsed ? (
          <div className="w-72 shrink-0 overflow-hidden border-l border-[color:var(--gc-line)]">{rightPanel}</div>
        ) : null}
      </div>
    </motion.div>
    </div>,
    document.body,
  )
}
