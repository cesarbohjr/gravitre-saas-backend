// @vitest-environment jsdom
/**
 * GravitreAIFloatBridge — mutation-proof test.
 *
 * This is the test the Phase 2 task explicitly requires: one that would
 * FAIL if Float were accidentally wired to a second, independent
 * useChat/state instance instead of forwarding the real `/ai` state
 * through unchanged. It asserts REFERENCE IDENTITY (`toBe`, not `toEqual`)
 * on the `messages` array and the `onSubmit`/`onInputChange` function
 * props — a lookalike implementation that reconstructed a new messages
 * array or a new no-op submit handler would fail this test even though it
 * might render visually identical content.
 *
 * `GravitreAIConversationTranscript` / `GravitreAIConversationComposer` are
 * mocked to capture props, following the exact pattern established in
 * __tests__/gravitre/ai-conversation-core.test.ts (Phase 1). This file's
 * job is the bridge's forwarding behavior, not those leaf components'
 * rendering. `GravitreFloatingWorkspace` is mocked to a trivial passthrough
 * so this test is not coupled to drag/portal chrome (covered separately in
 * ai-floating-workspace.test.ts).
 */
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

vi.mock("@/hooks/use-account-profile", () => ({ useAccountProfile: () => ({ displayName: "Dana", email: "d@example.com" }) }))
vi.mock("next/navigation", () => ({
  usePathname: () => "/ai",
  useParams: () => ({}),
}))

const stubCalls: { transcript: Array<Record<string, unknown>>; composer: Array<Record<string, unknown>> } = {
  transcript: [],
  composer: [],
}

vi.mock("@/components/gravitre/assistant/chat-transcript", () => ({
  ChatTranscript: () => null,
}))
vi.mock("@/components/gravitre/assistant/shared-chat-composer-controls", () => ({
  SharedChatComposerControls: () => null,
}))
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
vi.mock("@/components/gravitre/ai-floating-workspace", () => ({
  GravitreFloatingWorkspace: ({ children }: { children: unknown }) => children,
}))

import { GravitreAIFloatBridge } from "@/app/(app)/ai/_components/ai-workspace-float-bridge"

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

describe("GravitreAIFloatBridge — same-conversation proof", () => {
  it("forwards the exact same messages array reference given by the /ai caller (not a copy)", () => {
    const realMessages = [{ id: "m1", role: "user" as const, parts: [] }]
    root = createRoot(container)
    act(() => {
      root!.render(
        createElement(GravitreAIFloatBridge, {
          presence: "ready",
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
    // Reference identity, not structural equality — proves no copy/second
    // array was constructed anywhere in the bridge.
    expect(forwarded.messages).toBe(realMessages)
    expect(forwarded.conversationId).toBe("conv-real-1")
  })

  it("gives the answer's sources to the transcript, as the full page does", () => {
    const basis = { contextSources: { summary: "", used: [], skipped: [] }, contextExplanation: "Used 1 document.", explainability: { summary: "From the manual" } }
    root = createRoot(container)
    act(() => {
      root!.render(
        createElement(GravitreAIFloatBridge, {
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
        createElement(GravitreAIFloatBridge, {
          presence: "ready",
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
    // Would fail if the bridge ever swapped in a fresh/no-op handler instead
    // of the real caller-supplied one (i.e. a second, independent instance).
    expect(forwarded.onSubmit).toBe(realOnSubmit)
    expect(forwarded.onInputChange).toBe(realOnInputChange)

    // And actually invoking the forwarded handler proves it reaches the
    // real caller function, not a stand-in.
    ;(forwarded.onSubmit as () => void)()
    expect(realOnSubmit).toHaveBeenCalledTimes(1)
  })

  it("passes conversation approval state (pendingTask/executionResult) through unchanged", () => {
    const pendingTask = { title: "Reconnect HubSpot" } as never
    root = createRoot(container)
    act(() => {
      root!.render(
        createElement(GravitreAIFloatBridge, {
          presence: "needs_approval",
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
