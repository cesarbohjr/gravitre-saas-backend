import { describe, expect, it } from "vitest"
import { serverErrorMessage } from "@/lib/voice-socket-reconnect"

// Voice → Front (2026-12-13): when server STT dies, Pipecat sends an RTVI-shaped error with the
// reason under data.error; the client read only the top level and said "Voice session failed".
describe("voice server error message", () => {
  it("reads the reason from an RTVI error", () => {
    expect(serverErrorMessage({ label: "rtvi-ai", type: "error", data: { error: "STT service unavailable", fatal: false } }))
      .toBe("STT service unavailable")
  })
  it("prefers the top-level error Core/Voice sends", () => {
    expect(serverErrorMessage({ type: "error", error: "Speech recognition stopped working. Reconnecting.", error_class: "stt_unavailable" }))
      .toBe("Speech recognition stopped working. Reconnecting.")
  })
  it("falls back when there is no usable reason", () => {
    expect(serverErrorMessage({ type: "error" })).toBe("Voice session failed")
    expect(serverErrorMessage({ type: "error", error: "  ", data: { error: 42 } })).toBe("Voice session failed")
  })
})
