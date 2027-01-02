// @vitest-environment jsdom
/**
 * GravitreAIWorkspaceShell — Phase 3 Expanded/Fullscreen window shell.
 *
 * Covers B9's explicit accessibility asks:
 *  - Expanded: a window over the page. role="dialog" aria-modal="true", focus inside it, and Escape or a
 *    click outside returns to the launcher.
 *  - Fullscreen: role="dialog" aria-modal="true", real focus trap engaged
 *    on mount (first focusable gets focus), Escape calls onExitFullscreen.
 *  - Float's non-modal contract is verified separately in
 *    ai-floating-workspace.test.ts.
 */
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

import { choose, menuItem, openMenu, prepareMenus } from "../helpers/chat-menu"
import {
  GravitreAIWorkspaceShell,
  type GravitreAIWorkspaceShellProps,
} from "@/components/gravitre/ai-workspace-shell"

prepareMenus()
let container: HTMLDivElement
let root: Root | null = null

beforeEach(() => {
  container = document.createElement("div")
  document.body.appendChild(container)
})

afterEach(() => {
  if (root) {
    act(() => {
      root!.unmount()
    })
    root = null
  }
  container.remove()
  document.body.querySelectorAll("[data-gravitre-ai-shell]").forEach((el) => el.remove())
})

function baseProps(overrides: Partial<GravitreAIWorkspaceShellProps> = {}): GravitreAIWorkspaceShellProps {
  return {
    mode: "expanded",
    presence: "ready",
    leftPanel: createElement("button", { id: "left-btn" }, "left"),
    rightPanel: createElement("button", { id: "right-btn" }, "right"),
    leftCollapsed: false,
    onToggleLeft: vi.fn(),
    rightCollapsed: false,
    onToggleRight: vi.fn(),
    onMinimizeToFloat: vi.fn(),
    onEnterFullscreen: vi.fn(),
    onExitFullscreen: vi.fn(),
    onClose: vi.fn(),
    children: createElement("button", { id: "center-btn" }, "center"),
    ...overrides,
  }
}

describe("GravitreAIWorkspaceShell — Expanded mode", () => {
  it("portals to document.body as a modal dialog with focus inside", () => {
    root = createRoot(container)
    act(() => {
      root!.render(createElement(GravitreAIWorkspaceShell, baseProps({ mode: "expanded" })))
    })
    const shell = document.body.querySelector("[data-gravitre-ai-shell]")
    expect(shell).not.toBeNull()
    expect(shell?.getAttribute("role")).toBe("dialog")
    expect(shell?.getAttribute("aria-modal")).toBe("true")
    expect(shell?.contains(document.activeElement)).toBe(true)
    expect(shell?.getAttribute("data-gravitre-ai-shell-mode")).toBe("expanded")
  })

  it("Escape and a click outside return to the launcher", () => {
    const onExitFullscreen = vi.fn()
    const onClose = vi.fn()
    root = createRoot(container)
    act(() => {
      root!.render(createElement(GravitreAIWorkspaceShell, baseProps({ mode: "expanded", onExitFullscreen, onClose })))
    })
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }))
    })
    expect(onExitFullscreen).not.toHaveBeenCalled()
    expect(onClose).toHaveBeenCalledTimes(1)
    act(() => (document.querySelector("[data-gravitre-ai-scrim]") as HTMLElement).click())
    expect(onClose).toHaveBeenCalledTimes(2)
  })

  it("renders an Expand ('Fullscreen') control that calls onEnterFullscreen, not onExitFullscreen", () => {
    const onEnterFullscreen = vi.fn()
    root = createRoot(container)
    act(() => {
      root!.render(createElement(GravitreAIWorkspaceShell, baseProps({ mode: "expanded", onEnterFullscreen })))
    })
    const button = document.body.querySelector(
      "[data-gravitre-ai-shell] button[aria-label='Fullscreen']",
    ) as HTMLButtonElement
    expect(button).toBeTruthy()
    act(() => {
      button.click()
    })
    expect(onEnterFullscreen).toHaveBeenCalledTimes(1)
  })
})

describe("GravitreAIWorkspaceShell — Fullscreen mode", () => {
  it("portals with role='dialog' aria-modal='true'", () => {
    root = createRoot(container)
    act(() => {
      root!.render(createElement(GravitreAIWorkspaceShell, baseProps({ mode: "fullscreen" })))
    })
    const shell = document.body.querySelector("[data-gravitre-ai-shell]")
    expect(shell?.getAttribute("role")).toBe("dialog")
    expect(shell?.getAttribute("aria-modal")).toBe("true")
    expect(shell?.getAttribute("data-gravitre-ai-shell-mode")).toBe("fullscreen")
  })

  it("engages a real focus trap on mount — first focusable descendant receives focus", () => {
    root = createRoot(container)
    act(() => {
      root!.render(createElement(GravitreAIWorkspaceShell, baseProps({ mode: "fullscreen" })))
    })
    // The shell's own header renders focusable buttons before `children`,
    // so the trap's "first focusable" is one of those, not our test button
    // — the important assertion is that focus landed SOMEWHERE inside the
    // portalled shell, proving the trap activated (see
    // use-focus-trap.test.ts for the detailed wrap-cycling proof).
    const shell = document.body.querySelector("[data-gravitre-ai-shell]") as HTMLElement
    expect(shell.contains(document.activeElement)).toBe(true)
  })

  it("Escape calls onExitFullscreen", () => {
    const onExitFullscreen = vi.fn()
    root = createRoot(container)
    act(() => {
      root!.render(createElement(GravitreAIWorkspaceShell, baseProps({ mode: "fullscreen", onExitFullscreen })))
    })
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }))
    })
    expect(onExitFullscreen).toHaveBeenCalledTimes(1)
  })

  it("an Escape that closed a pop-up inside it doesn't also leave full screen", () => {
    const onExitFullscreen = vi.fn()
    root = createRoot(container)
    act(() => {
      root!.render(createElement(GravitreAIWorkspaceShell, baseProps({ mode: "fullscreen", onExitFullscreen })))
    })
    const taken = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })
    taken.preventDefault()
    act(() => {
      window.dispatchEvent(taken)
    })
    expect(onExitFullscreen).not.toHaveBeenCalled()
  })

  it("renders an 'Exit fullscreen' control that calls onExitFullscreen", () => {
    const onExitFullscreen = vi.fn()
    root = createRoot(container)
    act(() => {
      root!.render(createElement(GravitreAIWorkspaceShell, baseProps({ mode: "fullscreen", onExitFullscreen })))
    })
    const button = document.body.querySelector(
      "[data-gravitre-ai-shell] button[aria-label='Exit fullscreen']",
    ) as HTMLButtonElement
    expect(button).toBeTruthy()
    act(() => {
      button.click()
    })
    expect(onExitFullscreen).toHaveBeenCalledTimes(1)
  })
})

describe("GravitreAIWorkspaceShell — shared window controls", () => {
  it("wires collapse-left/collapse-right/minimize-to-float/close to their callbacks", async () => {
    const onToggleLeft = vi.fn()
    const onToggleRight = vi.fn()
    const onMinimizeToFloat = vi.fn()
    const onClose = vi.fn()
    root = createRoot(container)
    act(() => {
      root!.render(
        createElement(
          GravitreAIWorkspaceShell,
          baseProps({ mode: "expanded", onToggleLeft, onToggleRight, onMinimizeToFloat, onClose }),
        ),
      )
    })
    for (const [label, called] of [
      ["Hide conversation history", onToggleLeft],
      ["Hide inspector", onToggleRight],
      ["Collapse to floating window", onMinimizeToFloat],
    ] as const) {
      await openMenu()
      await choose(label)
      expect(called, label).toHaveBeenCalledTimes(1)
    }
    // Was "Close to helper" here while the float window called the identical
    // action "Minimize to helper". One action needs one name, and nothing is
    // closed -- the window returns to the launcher with the conversation intact.
    act(() => (document.querySelector("button[aria-label='Minimize to helper']") as HTMLElement).click())
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it("does not render the left/right panel wrapper when collapsed flags are set for the right panel", () => {
    root = createRoot(container)
    act(() => {
      root!.render(createElement(GravitreAIWorkspaceShell, baseProps({ mode: "expanded", rightCollapsed: true })))
    })
    const shell = document.body.querySelector("[data-gravitre-ai-shell]") as HTMLElement
    expect(shell.querySelector("#right-btn")).toBeNull()
  })

  it("hides the inspect control when inspectorAvailable is false", async () => {
    root = createRoot(container)
    act(() => {
      root!.render(
        createElement(GravitreAIWorkspaceShell, baseProps({ inspectorAvailable: false, rightCollapsed: false })),
      )
    })
    await openMenu()
    expect(menuItem("Hide conversation history")).toBeTruthy()
    expect(menuItem("Show inspector")).toBeNull()
    expect(menuItem("Hide inspector")).toBeNull()
  })
})
