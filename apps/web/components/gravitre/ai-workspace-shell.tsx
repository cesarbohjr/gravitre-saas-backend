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
 *  - Expanded: `role="region"`, `aria-label`, NO `aria-modal`, no focus
 *    trap — same non-modal contract as Float (B1: "not a modal, by
 *    construction"). Confirmed no `Dialog`/`AlertDialog` wrapper here.
 *  - Fullscreen: `role="dialog"` `aria-modal="true"`, WITH a real focus
 *    trap (`useFocusTrap`) — the only mode where trapping is correct,
 *    since nothing else is visibly interactive at that point.
 *  - Escape closes Fullscreen → Expanded. Escape does nothing in Expanded
 *    mode (Expanded has no modal semantics to escape from, same reasoning
 *    as Float never closing on Escape).
 *  - Reduced motion: `useMotionPrefs()` (`lib/animations.ts`) — the exact
 *    hook the architecture doc's B9 cites as already used by
 *    `conversation-sidebar.tsx`/`gravitre-chat-avatar.tsx`. Not reinvented.
 *
 * Portal-rendered to `document.body`, same reasoning as
 * `GravitreFloatingWorkspace`.
 */

import { GravitreMark } from "@/components/brand/gravitre-mark"
import { useEffect, useRef, type ReactNode } from "react"
import { createPortal } from "react-dom"
import { motion } from "framer-motion"
import { NucleoPanelToggle } from "@/components/icons/nucleo/semantic"
import { ChatWindowControls } from "@/components/gravitre/chat-window-controls"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { MOTION, NUCLEO_SIZE, TYPE, WINDOW_CHROME } from "@/lib/design-system"
import { GRAVITRE_AI_WORKSPACE_LAYOUT_ID } from "@/lib/gravitre-ai-presentation"
import { useMotionPrefs } from "@/lib/animations"
import { useFocusTrap } from "@/hooks/use-focus-trap"
import {
  GRAVITRE_HELPER_PRESENCE_COPY,
  GRAVITRE_HELPER_PRESENCE_DOT,
  type GravitreHelperPresence,
} from "@/lib/gravitre-ai-presence"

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
  titleAccessory?: ReactNode
  /** Centre of the header — the Conversation / Work / Split switch. */
  headerAccessory?: ReactNode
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
  titleAccessory,
  headerAccessory,
  children,
}: GravitreAIWorkspaceShellProps) {
  const isFullscreen = mode === "fullscreen"
  const containerRef = useRef<HTMLDivElement | null>(null)
  const { reduced: reduceMotion } = useMotionPrefs()

  // Fullscreen is where work happens: land in the composer, not on the first tab.
  useFocusTrap(containerRef, isFullscreen, "textarea:not([disabled])")

  useEffect(() => {
    if (!isFullscreen) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return // A pop-up inside it took this one.
      // Escape must NOT close Float (no modal semantics there) — this
      // listener only exists while mode === "fullscreen", so it structurally
      // cannot fire for Float. It also does nothing in Expanded mode itself
      // (Expanded is non-modal, same as Float).
      event.preventDefault()
      onExitFullscreen()
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [isFullscreen, onExitFullscreen])

  if (typeof document === "undefined") return null

  const copy = GRAVITRE_HELPER_PRESENCE_COPY[presence]

  return createPortal(
    <motion.div
      ref={containerRef}
      layoutId={reduceMotion ? undefined : GRAVITRE_AI_WORKSPACE_LAYOUT_ID}
      tabIndex={-1}
      initial={reduceMotion ? false : { opacity: 0, scale: 0.98 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={reduceMotion ? { opacity: 0 } : { opacity: 0, scale: 0.98 }}
      transition={{ duration: reduceMotion ? 0 : MOTION.major, ease: [0.22, 1, 0.36, 1] }}
      className={cn(
        "pointer-events-auto fixed z-[85] flex flex-col overflow-hidden focus:outline-none",
        WINDOW_CHROME.frame,
        isFullscreen
          ? "inset-0 rounded-none"
          : "inset-3 rounded-[var(--g-radius-panel)] sm:inset-6 md:inset-x-12 md:inset-y-8",
      )}
      data-gravitre-ai-shell=""
      data-gravitre-ai-shell-mode={mode}
      data-gravitre-workspace-layout-id={reduceMotion ? "reduced-motion" : GRAVITRE_AI_WORKSPACE_LAYOUT_ID}
      role={isFullscreen ? "dialog" : "region"}
      aria-modal={isFullscreen ? true : undefined}
      aria-label="Gravitre workspace"
    >
      <div className={cn(WINDOW_CHROME.header, "justify-between")}>
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[var(--np-radius-sm)] bg-[color:var(--g-brand-soft)] text-[color:var(--g-brand)]">
            <GravitreMark title="" aria-hidden className="h-3 text-current" />
          </span>
          <div className="min-w-0">
            <p className={cn(TYPE.cardTitle, "truncate")}>Ask Gravitre</p>
            {titleAccessory}
          </div>
          <span
            className={cn(
              "ml-1 hidden shrink-0 items-center gap-1.5 rounded-full bg-[color:var(--g-surface-2)] px-1.5 py-0.5 text-[11px] font-medium sm:flex",
              copy.tone,
            )}
          >
            <span className={cn("h-1.5 w-1.5 rounded-full", GRAVITRE_HELPER_PRESENCE_DOT[presence])} aria-hidden />
            {copy.label}
          </span>
        </div>
        {headerAccessory ? (
          <div className="mx-2 hidden min-w-0 flex-1 justify-center sm:flex">{headerAccessory}</div>
        ) : null}
        <ChatWindowControls
          surface={isFullscreen ? "fullscreen" : "expanded"}
          handlers={{
            fullscreen: onEnterFullscreen,
            exitFullscreen: onExitFullscreen,
            collapseToFloat: onMinimizeToFloat,
            minimizeToHelper: onClose,
            dock: onDock,
          }}
          leading={
            <>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="h-9 w-9 sm:h-8 sm:w-8"
            aria-label={leftCollapsed ? "Show conversation history" : "Hide conversation history"}
            aria-pressed={!leftCollapsed}
            onClick={onToggleLeft}
          >
            <NucleoPanelToggle width={NUCLEO_SIZE.row} height={NUCLEO_SIZE.row} />
          </Button>
          {inspectorAvailable ? (
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="h-9 w-9 sm:h-8 sm:w-8"
            aria-label={rightCollapsed ? "Show inspector" : "Hide inspector"}
            aria-pressed={!rightCollapsed}
            onClick={onToggleRight}
          >
            <NucleoPanelToggle width={NUCLEO_SIZE.row} height={NUCLEO_SIZE.row} className="scale-x-[-1]" />
          </Button>
          ) : null}
            </>
          }
        />
      </div>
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
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-background">{children}</div>
        {/*
          GravitreAIRightPanel is new (Phase 3) and has no pre-existing
          collapse contract to preserve, so a simple mount/unmount collapse
          is the right amount of engineering here.
        */}
        {!rightCollapsed ? (
          <div className="w-72 shrink-0 overflow-hidden border-l border-divide">{rightPanel}</div>
        ) : null}
      </div>
    </motion.div>,
    document.body,
  )
}
