import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { ChatTranscript } from "@/components/gravitre/assistant/chat-transcript"

// A turn that errored while a tool call was in flight used to keep spinning
// "Running 1 tool…" forever, with the error only in a toast.
const msgs = [
  { id: "u1", role: "user", parts: [{ type: "text", text: "How is my SLA goal doing?" }] },
  {
    id: "a1",
    role: "assistant",
    parts: [{ type: "tool-searchKnowledgeBase", toolCallId: "t1", state: "input-available", input: { query: "sla" } }],
  },
] as never

describe("failed turns in the transcript", () => {
  it("shows an unfinished tool call as stopped once the turn has ended", () => {
    const html = renderToStaticMarkup(<ChatTranscript messages={msgs} status="error" onRegenerate={() => {}} />)
    expect(html).toContain('data-state="stopped"')
    expect(html).not.toContain('data-state="running"')
    expect(html).not.toContain("animate-spin")
    expect(html).toContain("Searching knowledge base didn’t finish")
  })

  it("puts the failure and a retry in the thread", () => {
    const html = renderToStaticMarkup(<ChatTranscript messages={msgs} status="error" onRegenerate={() => {}} />)
    expect(html).toContain("data-gvc-failed-turn-card")
    expect(html).toContain("Try again")
  })

  it("shows no failure card when the turn is fine", () => {
    const html = renderToStaticMarkup(<ChatTranscript messages={msgs} status="ready" />)
    expect(html).not.toContain("data-gvc-failed-turn-card")
  })
})
