// @vitest-environment jsdom
/** What opens from a Chat window opens above it, and Escape closes the nearest thing only. */
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, expect, it, vi } from "vitest"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/home", useSearchParams: () => new URLSearchParams() }))

import { ConnectedFilePickerDialog } from "@/app/(app)/ai/_components/connected-file-picker-dialog"
import { ConversationSidebar } from "@/components/gravitre/assistant/conversation-sidebar"
import { GravitreAIWorkspaceShell } from "@/components/gravitre/ai-workspace-shell"
import { choose, openMenu, prepareMenus } from "../helpers/chat-menu"

prepareMenus()
vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200, headers: { "content-type": "application/json" } })))
let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  document.body.innerHTML = ""
})
const show = async (...nodes: ReturnType<typeof createElement>[]) => {
  const host = document.body.appendChild(document.createElement("div"))
  root = createRoot(host)
  await act(async () => root!.render(createElement("div", null, ...nodes)))
}
const layer = (el: Element | null) => Number(/(?:^|\s)z-\[?(\d+)\]?/.exec(el?.getAttribute("class") ?? "")?.[1])
const shell = (onClose: () => void, children: unknown) =>
  createElement(GravitreAIWorkspaceShell, {
    key: "shell", mode: "expanded", presence: "ready", onMinimizeToFloat: vi.fn(), onEnterFullscreen: vi.fn(), onExitFullscreen: vi.fn(), onClose,
    leftPanel: children, leftCollapsed: false, onToggleLeft: vi.fn(), centerPanel: null, rightPanel: null, rightCollapsed: true, onToggleRight: vi.fn(),
  } as never)

it("Browse files opens above the Chat window", async () => {
  await show(shell(vi.fn(), null), createElement(ConnectedFilePickerDialog, { key: "pick", open: true, onOpenChange: vi.fn(), selected: [], onConfirm: vi.fn() }))
  const window = layer(document.querySelector("[data-gravitre-ai-shell]"))
  expect(window).toBe(85)
  for (const part of ["dialog-content", "dialog-overlay"]) expect(layer(document.querySelector(`[data-slot="${part}"]`)), part).toBeGreaterThan(window)
})

const now = new Date().toISOString()
const sidebar = createElement(ConversationSidebar, {
  conversations: [{ id: "c", title: "Tickets", created_at: now, updated_at: now }], activeConversationId: "c", onSelect: vi.fn(), onNew: vi.fn(), onDelete: vi.fn(),
  onArchive: vi.fn(), onRename: vi.fn(), onBulkDelete: vi.fn(), isOpen: true, onToggle: vi.fn(),
} as never)

it("Escape while renaming a conversation leaves the window open, and deleting one asks above it", async () => {
  const onClose = vi.fn()
  await show(shell(onClose, sidebar))
  const label = "Conversation options"
  await openMenu(label)
  await choose("Rename")
  const box = document.querySelector<HTMLInputElement>('input[aria-label="Conversation title"]')!
  const escape = () => act(async () => void (document.activeElement ?? document.body).dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })))
  act(() => box.focus())
  await escape()
  expect(document.querySelector('input[aria-label="Conversation title"]')).toBeNull()
  expect(onClose).not.toHaveBeenCalled()
  await openMenu(label)
  await choose("Delete")
  for (const part of ["alert-dialog-content", "alert-dialog-overlay"]) expect(layer(document.querySelector(`[data-slot="${part}"]`)), part).toBe(90)
})
