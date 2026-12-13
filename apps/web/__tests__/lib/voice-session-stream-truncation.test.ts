import { beforeEach, describe, expect, it, vi } from "vitest"

// Audit: a mid-stream network loss rejected outside any try (no turn completion, no state), and a
// stream that ended without voice.turn.complete returned ok:true, so a partial reply looked finished.
const mocks = vi.hoisted(() => ({ apiFetch: vi.fn() }))
vi.mock("@/lib/fetcher", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  apiFetch: mocks.apiFetch,
}))
import { streamVoiceSessionTurn, VOICE_REPLY_CUT_OFF } from "@/lib/tier1-voice-client"

const enc = new TextEncoder()
const line = (event: Record<string, unknown>) => enc.encode(`${JSON.stringify(event)}\n`)
function streamOf(chunks: Uint8Array[], failAfter = false) {
  let i = 0
  // Delivered one by one on pull, so a failure arrives after the chunks were read (error() would drop them).
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      if (i < chunks.length) controller.enqueue(chunks[i++])
      else if (failAfter) controller.error(new TypeError("network lost"))
      else controller.close()
    },
  })
}
const reply = (body: ReadableStream<Uint8Array>) => new Response(body, { status: 200 })

beforeEach(() => mocks.apiFetch.mockReset())

describe("streamVoiceSessionTurn: a cut-off reply is never a finished one", () => {
  it("a complete turn is ok", async () => {
    mocks.apiFetch.mockResolvedValue(reply(streamOf([line({ type: "voice.text.delta", delta: "Hi" }), line({ type: "voice.turn.complete", text: "Hi" })])))
    const r = await streamVoiceSessionTurn({ text: "hello" })
    expect(r.ok).toBe(true)
    expect(r.truncated).toBeUndefined()
  })

  it("a stream that ends without saying how the turn ended is cut off", async () => {
    mocks.apiFetch.mockResolvedValue(reply(streamOf([line({ type: "voice.text.delta", delta: "I'll send the" })])))
    const r = await streamVoiceSessionTurn({ text: "send it" })
    expect(r).toMatchObject({ ok: false, truncated: true, error: VOICE_REPLY_CUT_OFF })
    expect(r.events).toHaveLength(1)
  })

  it("a network loss mid-stream resolves as cut off instead of rejecting", async () => {
    mocks.apiFetch.mockResolvedValue(reply(streamOf([line({ type: "voice.text.delta", delta: "Sending" })], true)))
    const r = await streamVoiceSessionTurn({ text: "send it" })
    expect(r).toMatchObject({ ok: false, truncated: true })
    expect(r.events[0]).toMatchObject({ type: "voice.text.delta" })
  })

  it("a barge-in abort mid-stream is a cancellation, not an error", async () => {
    const abort = new AbortController()
    abort.abort()
    mocks.apiFetch.mockResolvedValue(reply(streamOf([line({ type: "voice.text.delta", delta: "Sending" })], true)))
    const r = await streamVoiceSessionTurn({ text: "send it", signal: abort.signal })
    expect(r.ok).toBe(true)
    expect(r.events.at(-1)).toMatchObject({ type: "voice.turn.cancelled", reason: "client_abort" })
  })

  it("a server-reported error or cancel counts as a known ending", async () => {
    for (const type of ["voice.error", "voice.turn.cancelled"]) {
      mocks.apiFetch.mockResolvedValue(reply(streamOf([line({ type })])))
      expect((await streamVoiceSessionTurn({ text: "x" })).truncated).toBeUndefined()
    }
  })
})
