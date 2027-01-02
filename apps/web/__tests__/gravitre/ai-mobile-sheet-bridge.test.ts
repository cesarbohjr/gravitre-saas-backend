// @vitest-environment jsdom
/**
 * GravitreAIMobileSheetBridge — mutation-proof test, same technique as
 * __tests__/gravitre/ai-workspace-float-bridge.test.ts: asserts REFERENCE
 * IDENTITY (`toBe`, not `toEqual`) on the `messages` array and the
 * `onSubmit`/`onInputChange` function props forwarded into
 * `GravitreAIConversationTranscript`/`GravitreAIConversationComposer` — the
 * SAME leaf components desktop's Float/Expanded/Fullscreen bridges use.
 *
 * This is the direct evidence for this phase's required test (a): "the
 * mobile sheet shares the same conversation state as desktop." A lookalike
 * implementation that reconstructed a new messages array or a fresh no-op
 * submit handler for mobile would fail this test even if it rendered
 * visually identical content.
 */
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const stubCalls: { transcript: Array<Record<string, unknown>>; composer: Array<Record<string, unknown>> } = {
  transcript: [],
  composer: [],
}

vi.mock("@/hooks/use-account-profile", () => ({ useAccountProfile: () => ({ displayName: "Dana", email: "d@example.com" }) }))
vi.mock("@/components/gravitre/ai-conversation-core", () => ({
  GravitreAIConversationTranscript: (props: Record<string, unknown>) => {
    stubCalls.transcript.push(props)
    return null
  },
  GravitreAIConversationComposer: (props: Record<string, unknown>) => {
    stubCalls.composer.push(props)
    return null
  },
}))
vi.mock("@/components/gravitre/ai-mobile-sheet", () => ({
  GravitreAIMobileSheet: ({ children, menu }: { children: unknown; menu: unknown }) => [
    createElement(ChatWindowControls, { key: "controls", surface: "float", handlers: {}, menu: menu as never }),
    createElement("div", { key: "body" }, children as never),
  ],
}))
vi.mock("@/components/gravitre/ai-work-canvas", () => ({ GravitreAIWorkCanvas: () => null }))
vi.mock("@/components/gravitre/assistant/task-side-panel", () => ({ TaskSidePanel: () => null }))
vi.mock("@/components/gravitre/ai-context-indicator", () => ({ GravitreAIContextIndicator: () => null }))

import { ChatWindowControls } from "@/components/gravitre/chat-window-controls"
import { choose, menuItem, openMenu, prepareMenus } from "../helpers/chat-menu"
import { GravitreAIMobileSheetBridge } from "@/app/(app)/ai/_components/ai-mobile-sheet-bridge"

prepareMenus()
let container: HTMLDivElement
let root: Root | null = null

beforeEach(() => {
  stubCalls.transcript = []
  stubCalls.composer = []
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
})

describe("GravitreAIMobileSheetBridge — same-conversation proof (test requirement a)", () => {
  it("forwards the exact same messages array reference given by the /ai caller (not a copy)", () => {
    const realMessages = [{ id: "m1", role: "user" as const, parts: [] }]
    root = createRoot(container)
    act(() => {
      root!.render(
        createElement(GravitreAIMobileSheetBridge, {
          mode: "float",
          presence: "ready",
          onModeChange: vi.fn(),
          onClose: vi.fn(),
          messages: realMessages,
          status: "ready",
          conversationId: "conv-real-1",
          input: "",
          onInputChange: vi.fn(),
          onSubmit: vi.fn(),
          canSubmit: false,
          voiceEntitled: false,
        }),
      )
    })
    expect(stubCalls.transcript.length).toBeGreaterThanOrEqual(1)
    const forwarded = stubCalls.transcript.at(-1)!
    // Reference identity, not structural equality — this is the proof that
    // the mobile sheet is not a second, independent conversation instance.
    expect(forwarded.messages).toBe(realMessages)
    expect(forwarded.conversationId).toBe("conv-real-1")
  })

  it("gives the answer's sources to the transcript, as the full page does", () => {
    const basis = { contextSources: { summary: "", used: [], skipped: [] }, contextExplanation: "Used 1 document.", explainability: { summary: "From the manual" } }
    root = createRoot(container)
    act(() => {
      root!.render(
        createElement(GravitreAIMobileSheetBridge, {
          ...basis,
          presence: "ready",
          onClose: vi.fn(),
          messages: [],
          status: "ready",
          input: "",
          onInputChange: vi.fn(),
          onSubmit: vi.fn(),
          canSubmit: false,
          voiceEntitled: false,
        }),
      )
    })
    const shown = stubCalls.transcript.at(-1)!
    for (const [name, value] of Object.entries(basis)) expect(shown[name]).toBe(value)
  })

  it("forwards the exact same onSubmit/onInputChange function identity given by the /ai caller", () => {
    const realOnSubmit = vi.fn()
    const realOnInputChange = vi.fn()
    root = createRoot(container)
    act(() => {
      root!.render(
        createElement(GravitreAIMobileSheetBridge, {
          mode: "expanded",
          presence: "ready",
          onModeChange: vi.fn(),
          onClose: vi.fn(),
          messages: [],
          status: "ready",
          input: "draft text",
          onInputChange: realOnInputChange,
          onSubmit: realOnSubmit,
          canSubmit: true,
          voiceEntitled: false,
        }),
      )
    })
    expect(stubCalls.composer.length).toBeGreaterThanOrEqual(1)
    const forwarded = stubCalls.composer.at(-1)!
    expect(forwarded.input).toBe("draft text")
    expect(forwarded.onSubmit).toBe(realOnSubmit)
    expect(forwarded.onInputChange).toBe(realOnInputChange)

    // Invoking the forwarded handler proves it reaches the real caller
    // function, not a mobile-only stand-in.
    ;(forwarded.onSubmit as () => void)()
    expect(realOnSubmit).toHaveBeenCalledTimes(1)
  })

  it("passes conversation approval state (pendingTask/executionResult) through unchanged, matching desktop's bridges", () => {
    const pendingTask = { title: "Reconnect HubSpot" } as never
    root = createRoot(container)
    act(() => {
      root!.render(
        createElement(GravitreAIMobileSheetBridge, {
          mode: "fullscreen",
          presence: "needs_approval",
          onModeChange: vi.fn(),
          onClose: vi.fn(),
          messages: [],
          status: "ready",
          dialogueMode: "execute",
          pendingTask,
          input: "",
          onInputChange: vi.fn(),
          onSubmit: vi.fn(),
          canSubmit: false,
          voiceEntitled: false,
        }),
      )
    })
    const forwarded = stubCalls.transcript.at(-1)!
    expect(forwarded.pendingTask).toBe(pendingTask)
    expect(forwarded.dialogueMode).toBe("execute")
  })
})

describe("GravitreAIMobileSheetBridge — approvals are never covered (Slice 1)", () => {
  function renderWith(dialogueMode: string) {
    root = createRoot(container)
    act(() => {
      root!.render(
        createElement(GravitreAIMobileSheetBridge, {
          mode: "float",
          presence: "needs_approval",
          onModeChange: vi.fn(),
          onClose: vi.fn(),
          messages: [],
          status: "ready",
          dialogueMode,
          pendingTask: { type: "execute", title: "Create CRM contact" } as never,
          canApprove: true,
          input: "",
          onInputChange: vi.fn(),
          onSubmit: vi.fn(),
          canSubmit: false,
          voiceEntitled: false,
        }),
      )
    })
  }
  const overlayOpen = () =>
    Array.from(container.querySelectorAll("button")).some((b) => b.textContent === "Back to conversation")

  it("stays on the conversation (where Approve/Reject render) while an approval is visible", () => {
    renderWith("confirm")
    expect(overlayOpen()).toBe(false)
    expect(container.querySelector('[data-gravitre-ai-runtime-state="needs_approval"]')).not.toBeNull()
  })

  it("opens the steps or the work of a pending task from the menu, and goes back", async () => {
    renderWith("execute")
    expect(overlayOpen()).toBe(false)
    await openMenu()
    await choose(menuItem("Show the steps") ? "Show the steps" : "Show the work")
    expect(overlayOpen()).toBe(true)
    act(() => [...container.querySelectorAll("button")].find((b) => b.textContent === "Back to conversation")!.click())
    expect(overlayOpen()).toBe(false)
  })
})
