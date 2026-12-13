import { describe, expect, it } from "vitest"
import { serverErrorMessage, decideSocketFailure, isTerminalServerErrorClass } from "@/lib/voice-socket-reconnect"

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

// Voice's reconnect contract (#638 7677663023): an STT or TTS failure mid-session sends one top-level
// error with error_class stt_unavailable or tts_unavailable, then closes with 1000. The client keeps the
// session wanted (not a refusal) and the close runs the reconnect ladder.
describe("Voice reconnect contract: STT/TTS unavailable", () => {
  it("is not a terminal refusal, so the following close reconnects", () => {
    for (const errorClass of ["stt_unavailable", "tts_unavailable"]) {
      expect(isTerminalServerErrorClass(errorClass)).toBe(false)
      expect(decideSocketFailure({ intentional: false, sessionActive: true, attempt: 0, everOpened: true }).action).toBe("reconnect")
    }
    for (const refusal of ["auth", "forbidden", "billing"]) expect(isTerminalServerErrorClass(refusal)).toBe(true)
  })
})
