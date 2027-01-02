"use client"

/**
 * The one implementation of the AI chat window controls, and the header that holds them.
 *
 * Which controls a surface has is decided by CHAT_WINDOW_CONTROLS in lib/chat-window-state.ts, so a
 * surface cannot quietly lose its way out. The approved design shows a few of them as icons; the rest,
 * with everything else a surface offers, are in the More menu beside them.
 */

import type { ReactNode } from "react"
import { Ellipsis, SquarePen } from "lucide-react"
import { GravitreMark } from "@/components/brand/gravitre-mark"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"
import { GRAVITRE_HELPER_PRESENCE_COPY, type GravitreHelperPresence } from "@/lib/gravitre-ai-presence"
import {
  NucleoClose,
  NucleoCollapse,
  NucleoExpand,
  NucleoFullscreen,
  NucleoMinimize,
  NucleoPanelToggle,
} from "@/components/icons/nucleo/semantic"
import {
  CHAT_WINDOW_CONTROL_LABELS,
  CHAT_WINDOW_HEADER_CONTROLS,
  controlsForSurface,
  type ChatSurface,
  type ChatWindowControlId,
} from "@/lib/chat-window-state"

export type ChatWindowControlHandlers = Partial<Record<ChatWindowControlId, () => void>>

const ICONS: Record<ChatWindowControlId, (props: { className?: string }) => ReactNode> = {
  expand: (p) => <NucleoExpand {...p} />,
  collapseToFloat: (p) => <NucleoMinimize {...p} />,
  fullscreen: (p) => <NucleoFullscreen {...p} />,
  exitFullscreen: (p) => <NucleoCollapse {...p} />,
  minimizeToHelper: (p) => <NucleoClose {...p} />,
  openAsFloat: (p) => <NucleoExpand {...p} />,
  dock: (p) => <NucleoPanelToggle {...p} />,
  undock: (p) => <NucleoPanelToggle {...p} />,
}

function HeaderIcon({
  label,
  onClick,
  children,
  ...rest
}: {
  label: string
  onClick: () => void
  children: ReactNode
  "data-chat-window-control"?: string
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button type="button" className="gc-ico" aria-label={label} onClick={onClick} {...rest}>
          {children}
        </button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}

export function ChatWindowControls({
  surface,
  handlers,
  onNewChat,
  menu,
  className,
}: {
  surface: ChatSurface
  handlers: ChatWindowControlHandlers
  onNewChat?: () => void
  /** Everything else this surface offers, as menu items. */
  menu?: ReactNode
  className?: string
}) {
  // A manifest entry with no handler would render a button that does nothing,
  // which is worse than the missing control it was meant to fix.
  const ids = controlsForSurface(surface).filter((id) => handlers[id])
  const shown = ids.filter((id) => CHAT_WINDOW_HEADER_CONTROLS[surface].includes(id))
  const more = ids.filter((id) => !shown.includes(id))
  // The small window has room for two icons, so New chat is the first thing in its menu.
  const newInMenu = surface === "float" || surface === "floating"

  const control = (id: ChatWindowControlId) => (
    <HeaderIcon key={id} label={CHAT_WINDOW_CONTROL_LABELS[id]} onClick={handlers[id]!} data-chat-window-control={id}>
      {ICONS[id]({})}
    </HeaderIcon>
  )

  return (
    <div className={cn("gc-acts", className)}>
      {onNewChat && !newInMenu ? (
        <HeaderIcon label="New chat" onClick={onNewChat}>
          <SquarePen aria-hidden />
        </HeaderIcon>
      ) : null}
      {shown.filter((id) => id !== "minimizeToHelper").map(control)}
      {more.length || menu || (onNewChat && newInMenu) ? (
        <DropdownMenu>
          <DropdownMenuTrigger type="button" className="gc-ico" aria-label="More chat options" title="More">
            <Ellipsis aria-hidden />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-64">
            {onNewChat && newInMenu ? <DropdownMenuItem onSelect={onNewChat}>New chat</DropdownMenuItem> : null}
            {menu}
            {more.length && menu ? <DropdownMenuSeparator /> : null}
            {more.map((id) => (
              <DropdownMenuItem key={id} onSelect={() => handlers[id]!()} data-chat-window-control={id}>
                {CHAT_WINDOW_CONTROL_LABELS[id]}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      ) : null}
      {shown.filter((id) => id === "minimizeToHelper").map(control)}
    </div>
  )
}

/** Mark, name, what this chat is called, and the controls. The same on every Chat window. */
export function ChatWindowHeader({
  title,
  presence,
  accessory,
  leading,
  controls,
  className,
  ...rest
}: {
  title?: string | null
  presence?: GravitreHelperPresence
  /** What this chat is about: the agent and the thing picked on the page. */
  accessory?: ReactNode
  leading?: ReactNode
  controls: ReactNode
  className?: string
  onPointerDown?: (event: React.PointerEvent<HTMLDivElement>) => void
  "data-window-drag-handle"?: string
}) {
  return (
    <div className={cn("gc-head", className)} {...rest}>
      {leading}
      <span className="gc-mark">
        <GravitreMark title="" aria-hidden />
      </span>
      <div className="min-w-0">
        <p className="gc-name">
          <span className="brand">Gravitre</span>
          <span className="gc-title">{title?.trim() && title !== "Chat" ? title : "New chat"}</span>
          {presence ? <span className="sr-only">{GRAVITRE_HELPER_PRESENCE_COPY[presence].label}</span> : null}
        </p>
        {accessory}
      </div>
      {controls}
    </div>
  )
}
