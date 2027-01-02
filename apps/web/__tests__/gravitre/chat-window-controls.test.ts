// @vitest-environment jsdom

/**
 * Renders the shared controls on every surface and asserts the thing that
 * actually went wrong in production: that a visible chat surface always offers a
 * working way out. The model tests in __tests__/lib/chat-window-state.test.ts
 * prove the manifest; these prove the manifest reaches the DOM as real buttons
 * with real handlers.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { createElement } from "react"
import { createRoot, type Root } from "react-dom/client"
import { act } from "react"
import { ChatWindowControls } from "@/components/gravitre/chat-window-controls"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import { choose, openMenu, prepareMenus } from "../helpers/chat-menu"
import {
  CHAT_WINDOW_CONTROL_LABELS,
  controlsForSurface,
  isExitControl,
  type ChatSurface,
} from "@/lib/chat-window-state"

;(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const SURFACES: ChatSurface[] = ["float", "expanded", "fullscreen", "embedded"]

prepareMenus()
let container: HTMLDivElement
let root: Root | null = null

beforeEach(() => {
  container = document.createElement("div")
  document.body.appendChild(container)
})

afterEach(() => {
  if (root) act(() => root!.unmount())
  root = null
  container.remove()
})

function renderSurface(surface: ChatSurface, handlers: Record<string, () => void>) {
  root = createRoot(container)
  act(() => {
    root!.render(createElement(ChatWindowControls, { surface, handlers }))
  })
}

/** Every handler the surface's manifest asks for, each a spy. */
function spiesFor(surface: ChatSurface) {
  const handlers: Record<string, ReturnType<typeof vi.fn>> = {}
  for (const id of controlsForSurface(surface)) handlers[id] = vi.fn()
  return handlers
}

describe.each(SURFACES)("ChatWindowControls on the %s surface", (surface) => {
  const button = (id: string) => container.querySelector(`[data-chat-window-control='${id}']`) as HTMLButtonElement | null

  it("offers every control in the manifest by name, as a button or in the menu", async () => {
    renderSurface(surface, spiesFor(surface))
    const inMenu = controlsForSurface(surface).filter((id) => !button(id))
    for (const id of controlsForSurface(surface)) {
      const btn = button(id)
      if (!btn) continue
      // Native buttons, not clickable divs: keyboard operation and focus come free.
      expect(btn.tagName).toBe("BUTTON")
      expect(btn.getAttribute("aria-label")).toBe(CHAT_WINDOW_CONTROL_LABELS[id])
    }
    if (!inMenu.length) return
    await openMenu()
    for (const id of inMenu) {
      const item = document.querySelector(`[role="menuitem"][data-chat-window-control='${id}']`)
      expect(item, `${surface} is missing control ${id}`).toBeTruthy()
      expect(item!.textContent).toBe(CHAT_WINDOW_CONTROL_LABELS[id])
    }
  })

  it("always shows a way out as a button, and every way out works", async () => {
    const handlers = spiesFor(surface)
    renderSurface(surface, handlers)
    const exitIds = controlsForSurface(surface).filter(isExitControl)
    expect(exitIds.some((id) => button(id))).toBe(true)
    for (const id of exitIds) {
      const btn = button(id)
      if (btn) act(() => btn.click())
      else {
        await openMenu()
        await choose(CHAT_WINDOW_CONTROL_LABELS[id])
      }
      expect(handlers[id], `${surface} exit ${id} did not fire`).toHaveBeenCalledTimes(1)
    }
  })

  it("renders no control it cannot actually perform", () => {
    // A button wired to nothing is worse than the missing control it replaced:
    // it looks like a way out and silently is not.
    renderSurface(surface, {})
    expect(container.querySelectorAll("[data-chat-window-control]")).toHaveLength(0)
  })
})

describe("surface-specific expectations", () => {
  it("fullscreen exposes both exit-fullscreen and a route back to the launcher", () => {
    const handlers = spiesFor("fullscreen")
    renderSurface("fullscreen", handlers)
    const exit = container.querySelector("[data-chat-window-control='exitFullscreen']") as HTMLButtonElement
    const min = container.querySelector("[data-chat-window-control='minimizeToHelper']") as HTMLButtonElement
    expect(exit).toBeTruthy()
    expect(min).toBeTruthy()
    act(() => exit.click())
    act(() => min.click())
    expect(handlers.exitFullscreen).toHaveBeenCalledTimes(1)
    expect(handlers.minimizeToHelper).toHaveBeenCalledTimes(1)
  })

  it("the embedded /ai surface can be turned into a real window", () => {
    // This surface shipped with no window controls at all, and /ai hides the
    // floating launcher, so it was a chat you could see and not leave.
    const handlers = spiesFor("embedded")
    renderSurface("embedded", handlers)
    const btn = container.querySelector("[data-chat-window-control='openAsFloat']") as HTMLButtonElement
    expect(btn).toBeTruthy()
    expect(btn.className).toContain("gc-ico") // 32px, 44px on touch: app/ai-chat.css
    act(() => btn.click())
    expect(handlers.openAsFloat).toHaveBeenCalledTimes(1)
  })

  it("keeps what a window adds to the menu alongside the shared controls", async () => {
    root = createRoot(container)
    act(() => {
      root!.render(
        createElement(ChatWindowControls, {
          surface: "expanded",
          handlers: spiesFor("expanded"),
          menu: createElement(DropdownMenuItem, null, "Hide context panel"),
        }),
      )
    })
    await openMenu()
    expect([...document.querySelectorAll('[role="menuitem"]')].map((item) => item.textContent)).toContain("Hide context panel")
    expect(container.querySelector("[data-chat-window-control='minimizeToHelper']")).toBeTruthy()
  })
})
