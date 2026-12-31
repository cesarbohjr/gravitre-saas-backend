import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { ChatTranscript } from "@/components/gravitre/assistant/chat-transcript"

const STATUS = "Reviewing context and memory"
const FIRST = "Nothing has been verified for this goal yet.\n\n"

function shown(parts: Array<{ text: string; state: string }>, isStreaming = true) {
  const messages = [
    { id: "u1", role: "user", parts: [{ type: "text", text: "How is my goal doing? Check our documents too." }] },
    { id: "a1", role: "assistant", parts: parts.map((part) => ({ type: "text", ...part })) },
  ] as never
  const html = renderToStaticMarkup(<ChatTranscript messages={messages} isStreaming={isStreaming} agentStatusLabel={STATUS} />)
  return html.includes(`>${STATUS}</span>`)
}

describe("an answer given in two parts", () => {
  it("still says what is being done after its first part", () => {
    expect(shown([{ text: FIRST, state: "done" }])).toBe(true)
  })

  it("stops saying so when the rest is being written, is written, or won't come", () => {
    expect(shown([{ text: FIRST, state: "done" }, { text: "I looked", state: "streaming" }])).toBe(false)
    expect(shown([{ text: FIRST, state: "done" }, { text: "I looked in your documents too.", state: "done" }])).toBe(false)
    expect(shown([{ text: FIRST, state: "done" }], false)).toBe(false)
  })

  it("doesn't mistake a pause between paragraphs, or an answer in one part, for more to come", () => {
    expect(shown([{ text: "One paragraph.\n\n", state: "streaming" }])).toBe(false)
    expect(shown([{ text: "The whole answer.", state: "done" }])).toBe(false)
  })
})
