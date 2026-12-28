import { afterEach, describe, expect, it, vi } from "vitest"
import { acquireVoiceMicrophoneStream } from "@/lib/voice-mic-capture"

afterEach(() => vi.unstubAllGlobals())

describe("when the browser won't give a microphone", () => {
  it.each([
    ["NotAllowedError", "Permission denied", /blocked.*Allow it for this site/],
    ["NotFoundError", "Requested device not found", /No microphone was found/],
    ["NotReadableError", "Could not start audio source", /Another app may be using/],
    ["TypeError", "x is undefined", /couldn't be started/],
  ])("%s says what to do next, never the browser's own words", async (name, raw, expected) => {
    const getUserMedia = vi.fn().mockRejectedValue(Object.assign(new Error(raw), { name }))
    vi.stubGlobal("navigator", { mediaDevices: { getUserMedia } })
    for (const deviceId of [null, "usb-mic"]) {
      const err = (await acquireVoiceMicrophoneStream({ flags: {} as never, deviceId }).catch((e: unknown) => e)) as Error
      expect(err.message).toMatch(expected)
      expect(err.message).not.toContain(raw)
      expect(err.name).toBe(name)
    }
  })
})
