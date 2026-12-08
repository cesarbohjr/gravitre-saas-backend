// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

/** A reply that was stopped or replaced while its audio was being synthesized must never start playing. */
const mocks = vi.hoisted(() => ({
  pending: [] as Array<(value: unknown) => void>,
  plays: 0,
}))
vi.mock("@/lib/tier1-voice-client", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  synthesizeViaElevenLabsDetailed: () => new Promise((resolve) => mocks.pending.push(resolve)),
}))
// No running AudioContext: playback goes through the HTMLAudio path.
vi.mock("@/lib/voice-playback-unlock", () => ({ unlockVoicePlayback: async () => null }))

import { useAgentVoicePlayback, type AgentVoicePlayback } from "@/hooks/use-agent-voice-playback"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

class FakeAudio {
  src: string
  onended: (() => void) | null = null
  onerror: (() => void) | null = null
  constructor(src: string) {
    this.src = src
  }
  play() {
    mocks.plays += 1
    return Promise.resolve()
  }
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
const ok = () => ({ ok: true, blob: new Blob(["audio"], { type: "audio/mpeg" }) })

beforeEach(() => {
  mocks.pending = []
  mocks.plays = 0
  vi.stubGlobal("Audio", FakeAudio)
  URL.createObjectURL = vi.fn(() => "blob:reply")
  URL.revokeObjectURL = vi.fn()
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

describe("useAgentVoicePlayback stop fence", () => {
  it("plays a reply that nobody stopped", async () => {
    let done!: Promise<void>
    act(() => {
      done = api.speak("The run is waiting for approval.", { messageId: "m1" })
    })
    await act(async () => {
      mocks.pending[0](ok())
      await done
    })
    expect(mocks.plays).toBe(1)
  })

  it("does not play a reply stopped while it was being synthesized", async () => {
    let done!: Promise<void>
    act(() => {
      done = api.speak("Done, the contact was created.", { messageId: "m1" })
    })
    act(() => api.stop())
    await act(async () => {
      mocks.pending[0](ok())
      await done
    })
    expect(mocks.plays).toBe(0)
    expect(api.isSpeaking).toBe(false)
  })

  it("does not play an older reply once a newer one has started", async () => {
    let first!: Promise<void>
    let second!: Promise<void>
    act(() => {
      first = api.speak("Old reply from the previous turn.", { messageId: "m1" })
    })
    act(() => {
      second = api.speak("New reply.", { messageId: "m2" })
    })
    await act(async () => {
      mocks.pending[0](ok())
      await first
    })
    expect(mocks.plays).toBe(0)
    await act(async () => {
      mocks.pending[1](ok())
      await second
    })
    expect(mocks.plays).toBe(1)
  })
})
