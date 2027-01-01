// @vitest-environment jsdom
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"
import type { UIMessage } from "ai"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as typeof ResizeObserver

vi.mock("swr", () => ({
  default: (key: string | null) =>
    key ? { data: { text: "Copper drums are stacked two high", document_title: "Handling manual", source_title: "Store handbook", source_id: "s1", position: 2, passages: 4 } } : {},
  useSWRConfig: () => ({ mutate: vi.fn() }),
}))
vi.mock("next/navigation", () => ({ usePathname: () => "/ai", useParams: () => ({}), useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }))

import { ChatTranscript } from "@/components/gravitre/assistant/chat-transcript"

let container: HTMLDivElement
let root: Root
beforeEach(() => {
  container = document.createElement("div")
  document.body.appendChild(container)
  root = createRoot(container)
})
afterEach(() => {
  act(() => root.unmount())
  container.remove()
})

const contextSources = { summary: "", skipped: [], used: [{ name: "Handling manual", kind: "Your knowledge", passages: ["p2"] }] }
const draw = (ids: [string, string]) => {
  const messages = [
    { id: ids[0], role: "user", parts: [{ type: "text", text: "What about copper?" }] },
    { id: ids[1], role: "assistant", parts: [{ type: "text", text: "Two high." }] },
  ] as UIMessage[]
  act(() => root.render(createElement(ChatTranscript, { messages, contextSources, conversationId: "c1" })))
}
const sources = () => container.querySelector<HTMLDetailsElement>('details:has([aria-label="Context used for this answer"])')!

describe("the sources under an answer", () => {
  it("stay open, with the passage, when the saved copy of the conversation replaces the one on screen", () => {
    draw(["live-1", "live-2"])
    sources().open = true
    act(() => sources().querySelector("li button")!.dispatchEvent(new MouseEvent("click", { bubbles: true })))
    expect(document.querySelector("blockquote")?.textContent).toBe("Copper drums are stacked two high")
    draw(["saved-1", "saved-2"])
    expect(sources().open).toBe(true)
    expect(document.querySelector("blockquote")?.textContent).toBe("Copper drums are stacked two high")
  })

  it("open the passage above the Chat window it is opened from", () => {
    draw(["a", "b"])
    act(() => sources().querySelector("li button")!.dispatchEvent(new MouseEvent("click", { bubbles: true })))
    for (const part of ["dialog-content", "dialog-overlay"]) {
      const layer = /(?:^|\s)z-\[(\d+)\]/.exec(document.querySelector(`[data-slot="${part}"]`)!.className)
      expect(Number(layer?.[1])).toBeGreaterThan(85)
      expect(document.querySelector(`[data-slot="${part}"]`)!.className).not.toContain("z-50")
    }
  })
})
