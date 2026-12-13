// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

/** Stopped while WebAudio was decoding, and the decode then fails: the HTMLAudio fallback must not play. */
const mocks = vi.hoisted(() => ({
  plays: 0,
  rejectDecode: null as null | ((e: unknown) => void),
}))
vi.mock("@/lib/tier1-voice-client", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  synthesizeViaElevenLabsDetailed: async () => ({ ok: true, blob: new Blob(["audio"], { type: "audio/mpeg" }) }),
}))
vi.mock("@/lib/voice-playback-unlock", () => ({
  unlockVoicePlayback: async () => ({
    state: "running",
    destination: {},
    decodeAudioData: () => new Promise((_resolve, reject) => { mocks.rejectDecode = reject }),
    createBufferSource: () => ({ connect() {}, start() { mocks.plays += 1 }, disconnect() {} }),
  }),
}))

import { useAgentVoicePlayback, type AgentVoicePlayback } from "@/hooks/use-agent-voice-playback"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

class FakeAudio {
  onended: (() => void) | null = null
  onerror: (() => void) | null = null
  constructor(public src: string) {}
  play() { mocks.plays += 1; return Promise.resolve() }
  pause() {}
}

let api: AgentVoicePlayback
function Probe({ onValue }: { onValue: (value: AgentVoicePlayback) => void }) {
  onValue(useAgentVoicePlayback())
  return null
}
const capture = (value: AgentVoicePlayback) => {
  api = value
}
let root: Root
let container: HTMLDivElement

beforeEach(() => {
  mocks.plays = 0
  mocks.rejectDecode = null
  vi.stubGlobal("Audio", FakeAudio)
  URL.createObjectURL = vi.fn(() => "blob:reply")
  URL.revokeObjectURL = vi.fn()
  if (!Blob.prototype.arrayBuffer) Blob.prototype.arrayBuffer = async () => new ArrayBuffer(4)
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
  act(() => root.render(<Probe onValue={capture} />))
})
afterEach(() => {
  act(() => root.unmount())
  container.remove()
  vi.unstubAllGlobals()
})

describe("useAgentVoicePlayback: Stop during decode", () => {
  it("does not fall back to HTMLAudio for a reply stopped while decoding", async () => {
    let done!: Promise<void>
    act(() => { done = api.speak("Done, the contact was created.", { messageId: "m1" }) })
    await act(async () => { for (let i = 0; i < 10 && !mocks.rejectDecode; i++) await Promise.resolve() })
    expect(mocks.rejectDecode).not.toBeNull()
    act(() => api.stop())
    await act(async () => { mocks.rejectDecode!(new Error("decode failed")); await done })
    expect(mocks.plays).toBe(0)
    expect(api.isSpeaking).toBe(false)
  })

  it("still falls back to HTMLAudio when nobody stopped it", async () => {
    let done!: Promise<void>
    act(() => { done = api.speak("The run is waiting.", { messageId: "m2" }) })
    await act(async () => { for (let i = 0; i < 10 && !mocks.rejectDecode; i++) await Promise.resolve() })
    await act(async () => { mocks.rejectDecode!(new Error("decode failed")); await done })
    expect(mocks.plays).toBe(1)
  })
})
