import { describe, it, expect } from "vitest"
import { createPlaybackGenerationFence, createAudioGenerationNegotiation, capturePlaybackRecovery } from "@/lib/voice-generation-fence"

describe("canonical generation and connection fences", () => {
  it("rejects stale, malformed and missing replies after repeated flushes", () => {
    const fence = createPlaybackGenerationFence()
    expect(fence.accept(1)).toBe(true)
    for (const id of [1, 2, 3]) {
      expect(fence.flush()).toBe(id)
      for (const invalid of [id, id - 1, undefined, NaN, -1]) expect(fence.accept(invalid)).toBe(false)
      expect(fence.accept(id + 1)).toBe(true)
    }
  })
  it("rejects audio before negotiation and latches strict protocol downgrade", () => {
    const protocol = createAudioGenerationNegotiation()
    expect(protocol.acceptsAudio()).toBe(false)
    expect(protocol.ready(true)).toBe("strict")
    expect(protocol.ready(true)).toBe("strict")
    expect(protocol.acceptsAudio()).toBe(true)
    expect(protocol.ready(false)).toBe("fault")
    expect(protocol.ready(true)).toBe("fault")
    expect(protocol.acceptsAudio()).toBe(false)
  })
  it("does not permit a legacy session to switch protocol midstream", () => {
    const protocol = createAudioGenerationNegotiation()
    expect(protocol.ready(undefined)).toBe("legacy")
    expect(protocol.ready(true)).toBe("fault")
  })
  it("invalidates pending sound recovery on socket, context or startup epoch change", () => {
    const a = {}, b = {}
    for (const change of [{socket:b}, {context:b}, {epoch:2}]) {
      let state = {socket:a, context:a, epoch:1}
      const valid = capturePlaybackRecovery(() => state)
      expect(valid()).toBe(true)
      state = {...state, ...change}
      expect(valid()).toBe(false)
    }
  })
})
