// @vitest-environment jsdom
/**
 * Slice 1 — Conversation / Work / Split in the expanded shell bridge, and the
 * runtime status line. Composition is presentation only: the transcript stays
 * mounted (hidden) in Work view and still receives the same messages array.
 */
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const calls = { transcript: [] as Array<Record<string, unknown>>, canvas: 0 }

vi.mock("@/components/gravitre/ai-conversation-core", () => ({
  GravitreAIConversationTranscript: (props: Record<string, unknown>) => {
    calls.transcript.push(props)
    return createElement("div", { "data-stub": "transcript" })
  },
  GravitreAIConversationComposer: () => null,
}))
vi.mock("@/components/gravitre/ai-left-panel", () => ({ GravitreAILeftPanel: () => null }))
vi.mock("@/components/gravitre/ai-right-panel", () => ({ GravitreAIRightPanel: () => null }))
vi.mock("@/components/gravitre/ai-context-indicator", () => ({ GravitreAIContextIndicator: () => null }))
vi.mock("@/components/gravitre/ai-work-canvas", () => ({
  GravitreAIWorkCanvas: () => {
    calls.canvas += 1
    return createElement("div", { "data-stub": "canvas" })
  },
}))
vi.mock("@/components/gravitre/ai-workspace-shell", () => ({
  GravitreAIWorkspaceShell: ({ menu, children }: { menu: unknown; children: unknown }) => [
    createElement(ChatWindowControls, { key: "header", surface: "expanded", handlers: {}, menu: menu as never }),
    createElement("div", { key: "body" }, children as never),
  ],
}))

import {
  GravitreAIWorkspaceShellBridge,
  type GravitreAIWorkspaceShellBridgeProps,
} from "@/app/(app)/ai/_components/ai-workspace-shell-bridge"
import { ChatWindowControls } from "@/components/gravitre/chat-window-controls"
import { choose, menuItem, openMenu, prepareMenus } from "../helpers/chat-menu"
import { writeCompositionPreference } from "@/lib/gravitre-ai-composition"

prepareMenus()
let container: HTMLDivElement
let root: Root | null = null

beforeEach(() => {
  calls.transcript = []
  calls.canvas = 0
  window.localStorage.clear()
  container = document.createElement("div")
  document.body.appendChild(container)
})

afterEach(() => {
  if (root) {
    act(() => root!.unmount())
    root = null
  }
  container.remove()
  window.localStorage.clear()
})

const realMessages = [{ id: "m1", role: "user" as const, parts: [] }]

function props(overrides: Partial<GravitreAIWorkspaceShellBridgeProps> = {}): GravitreAIWorkspaceShellBridgeProps {
  return {
    mode: "expanded",
    presence: "ready",
    onMinimizeToFloat: vi.fn(),
    onEnterFullscreen: vi.fn(),
    onExitFullscreen: vi.fn(),
    onClose: vi.fn(),
    leftCollapsed: true,
    onToggleLeft: vi.fn(),
    leftPanelProps: {
      conversations: [],
      activeConversationId: null,
      onSelect: vi.fn(),
      onNew: vi.fn(),
      onDelete: vi.fn(),
      onArchive: vi.fn(),
      onRename: vi.fn(),
      onBulkDelete: vi.fn(),
      isOpen: false,
      onToggle: vi.fn(),
    },
    rightCollapsed: true,
    onToggleRight: vi.fn(),
    rightPanelProps: {},
    liveActivityOpen: false,
    onToggleLiveActivity: vi.fn(),
    messages: realMessages,
    status: "ready",
    input: "",
    onInputChange: vi.fn(),
    onSubmit: vi.fn(),
    canSubmit: false,
    voiceEntitled: false,
    ...overrides,
  }
}

function render(p: GravitreAIWorkspaceShellBridgeProps) {
  root = createRoot(container)
  act(() => root!.render(createElement(GravitreAIWorkspaceShellBridge, p)))
}

const body = () => container.querySelector("[data-gravitre-ai-composition-body]")
const transcriptWrapper = () => container.querySelector('[data-stub="transcript"]')!.closest("[data-chat-scroll]") as HTMLElement

describe("composition", () => {
  it("is Conversation with no Work/Split switch when there is no work", async () => {
    render(props())
    expect(body()?.getAttribute("data-gravitre-ai-composition-body")).toBe("conversation")
    await openMenu()
    expect(menuItem("Work")).toBeNull()
    expect(menuItem("Split")).toBeNull()
    expect(calls.canvas).toBe(0)
  })

  it("stays on the conversation when work exists, and offers the work beside it", async () => {
    render(props({ executionResult: { success: true, title: "Created contact" } }))
    expect(body()?.getAttribute("data-gravitre-ai-composition-body")).toBe("conversation")
    expect(calls.canvas).toBe(0)
    await openMenu()
    await choose("Split")
    expect(body()?.getAttribute("data-gravitre-ai-composition-body")).toBe("split")
    expect(calls.canvas).toBeGreaterThan(0)
  })

  it("Work hides the transcript without unmounting it and keeps the same messages array", () => {
    writeCompositionPreference("work")
    render(props({ executionResult: { success: true, title: "Created contact" } }))
    expect(body()?.getAttribute("data-gravitre-ai-composition-body")).toBe("work")
    expect(transcriptWrapper().hidden).toBe(true)
    expect(calls.transcript.at(-1)!.messages).toBe(realMessages)
  })

  it("never hides a visible approval: Work falls back to Split", () => {
    writeCompositionPreference("work")
    render(
      props({
        dialogueMode: "confirm",
        canApprove: true,
        pendingTask: { type: "connector_action", status: "awaiting_confirm" },
      }),
    )
    expect(body()?.getAttribute("data-gravitre-ai-composition-body")).toBe("split")
    expect(transcriptWrapper().hidden).toBe(false)
    expect(container.querySelector("[data-gravitre-ai-runtime-state]")?.getAttribute("data-gravitre-ai-runtime-state")).toBe(
      "needs_approval",
    )
  })

  it("choosing a composition is remembered and re-renders from the store", async () => {
    render(props({ executionResult: { success: true, title: "Created contact" } }))
    await openMenu()
    await choose("Work")
    expect(window.localStorage.getItem("gravitre.ai.composition.v1")).toBe("work")
    expect(body()?.getAttribute("data-gravitre-ai-composition-body")).toBe("work")
  })
})
