import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { ChatTranscript } from "@/components/gravitre/assistant/chat-transcript"
import { INTERRUPTED_REPLY_NOTE, isInterruptedReply } from "@/lib/interrupted-reply"

// Audit finding 8: a cancelled voice reply with text was shown as an ordinary, finished reply.
const msgs = (cancelled: boolean) =>
  [
    { id: "u1", role: "user", parts: [{ type: "text", text: "Send Dana the follow-up" }] },
    {
      id: "a1",
      role: "assistant",
      parts: [{ type: "text", text: "I'll send the follow-up to Dana and" }],
      metadata: { originating_modality: "voice", cancelled },
    },
  ] as never

describe("interrupted replies are marked in the transcript", () => {
  it("a cancelled reply with text carries the interrupted note", () => {
    const html = renderToStaticMarkup(<ChatTranscript messages={msgs(true)} />)
    expect(html).toContain("I&#x27;ll send the follow-up to Dana and")
    expect(html).toContain(INTERRUPTED_REPLY_NOTE)
  })

  it("a finished reply has no note", () => {
    expect(renderToStaticMarkup(<ChatTranscript messages={msgs(false)} />)).not.toContain(INTERRUPTED_REPLY_NOTE)
  })

  it("only assistant messages with cancelled === true count", () => {
    expect(isInterruptedReply({ role: "assistant", metadata: { cancelled: true } })).toBe(true)
    expect(isInterruptedReply({ role: "assistant", metadata: { cancelled: "yes" } })).toBe(false)
    expect(isInterruptedReply({ role: "user", metadata: { cancelled: true } })).toBe(false)
    expect(isInterruptedReply(null)).toBe(false)
  })
})
