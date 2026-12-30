// @vitest-environment jsdom
import fs from "node:fs"
import path from "node:path"
import { act, Fragment } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { LiveVoiceWaveform, VoiceOrbTakeover } from "@/components/gravitre/assistant/voice-presentation"
import { createVoiceLive, type VoiceSound } from "@/lib/voice-live-sound"

let root: Root
let redrawn = 0
let host: HTMLDivElement

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} })
  redrawn = 0
  host = document.body.appendChild(document.createElement("div"))
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
})

const loud = (level: number): VoiceSound => ({ levels: Array(7).fill(level), amplitude: level })

describe("the microphone's live level", () => {
  it("moves the wave and the orb without redrawing what is around them", () => {
    const sound = createVoiceLive<VoiceSound>(null)
    function Transcript() {
      redrawn += 1
      return <p>The conversation</p>
    }
    act(() => root.render(
      <Fragment>
        <Transcript />
        <LiveVoiceWaveform speaker="user" sound={sound} />
        <VoiceOrbTakeover speaker="user" onExitVoice={() => {}} sound={sound} variant="contained" />
      </Fragment>,
    ))
    const wave = () => host.querySelector("[data-voice-waveform]")!
    const heights = () => [...wave().querySelectorAll<HTMLElement>(".gv-wave-bar")].map((bar) => bar.style.height)
    expect(wave().getAttribute("data-voice-waveform")).toBe("keyframe")
    const before = redrawn

    act(() => sound.set(loud(0)))
    const quiet = heights()
    for (let frame = 1; frame <= 60; frame++) act(() => sound.set(loud(frame / 60)))

    expect(wave().getAttribute("data-voice-waveform")).toBe("analyser")
    expect(heights()).not.toEqual(quiet)
    expect(redrawn).toBe(before)

    act(() => sound.set(null)) // Muted, or ended.
    expect(wave().getAttribute("data-voice-waveform")).toBe("keyframe")
  })

  it("is followed by nobody once its meters are gone", () => {
    const sound = createVoiceLive<VoiceSound>(null)
    let followers = 0
    const follow = sound.follow
    sound.follow = (changed) => {
      const stop = follow(changed)
      followers += 1
      return () => {
        followers -= 1
        stop()
      }
    }
    act(() => root.render(<LiveVoiceWaveform speaker="user" sound={sound} />))
    expect(followers).toBe(1)
    act(() => root.render(<p />))
    expect(followers).toBe(0)

    const gone = vi.fn()
    follow(gone)()
    sound.set(loud(1))
    expect(gone).not.toHaveBeenCalled()
  })

  it("is never kept as state of the page, neither by the frame nor by the block of sound", () => {
    const hook = fs.readFileSync(path.join(process.cwd(), "hooks/use-voice-duplex-session.ts"), "utf8")
    const frame = hook.slice(hook.indexOf("const startRaf = () => {"), hook.indexOf("const applyMicMuted"))
    const blocks = hook.split("onLevels: (snapshot) => {").slice(1).map((rest) => rest.slice(0, rest.indexOf("\n        }")))
    expect(frame).toContain("liveSound.set(")
    expect(blocks).toHaveLength(2)
    // The page and the composer hand it on. Following it there would redraw them, and the conversation with them.
    for (const file of ["app/(app)/ai/_components/ai-workspace.tsx", "components/gravitre/assistant/shared-chat-composer-controls.tsx"]) {
      expect(fs.readFileSync(path.join(process.cwd(), file), "utf8")).not.toContain("useVoiceLive(")
    }
    for (const often of [frame, ...blocks]) expect(often.replaceAll("setDuck(", "")).not.toMatch(/\bset[A-Z]\w*\(/)
  })
})
