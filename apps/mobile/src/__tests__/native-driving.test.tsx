// @vitest-environment jsdom
/// <reference types="vite/client" />
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { Driving, drivingHeading, drivingSub, waitingLine } from "../screens/Driving"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let host: HTMLDivElement
let root: Root
beforeEach(() => { host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
afterEach(() => { act(() => root.unmount()); host.remove() })
const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.trim() === text) as HTMLButtonElement | undefined

describe("Driving mode layout (slice 6)", () => {
  it("listening: state only, Core's waiting count, Mute and End; no answer text", async () => {
    const onMute = vi.fn()
    const onEnd = vi.fn()
    await act(async () => root.render(<Driving state="listening" workspace="Acme Inc." waiting={3} onMute={onMute} onEnd={onEnd} />))
    expect(host.querySelector('section[aria-label="Driving mode"]')).not.toBeNull()
    expect(host.querySelector(".drive-pill")?.textContent).toBe("Driving · Acme Inc.")
    expect(host.querySelector(".drive-h")?.textContent).toBe("Listening")
    expect(host.querySelector('[role="status"]')?.textContent).toContain("Just talk. Nothing to read.")
    expect(host.querySelector(".drive-wait")?.textContent).toBe("3 approvals wait until you’re parked")
    // The waiting line opens nothing: approvals are never decided while driving.
    expect(host.querySelector(".drive-wait button, .drive-wait a")).toBeNull()
    expect(host.querySelector(".chat, .talk-lines, .talk-quote")).toBeNull()
    expect(host.textContent).not.toMatch(/Approve|Reject|pick up|phone/i)
    const mute = button("Mute")!
    expect(mute.getAttribute("aria-pressed")).toBe("false")
    await act(async () => mute.click())
    expect(onMute).toHaveBeenCalledTimes(1)
    await act(async () => button("End")!.click())
    expect(onEnd).toHaveBeenCalledTimes(1)
  })

  it("answering: Stop instead of Mute; muted listening says so", async () => {
    const onStop = vi.fn()
    await act(async () => root.render(<Driving state="answering" workspace="Acme Inc." waiting={1} onStop={onStop} onMute={() => {}} onEnd={() => {}} />))
    expect(host.querySelector(".drive-h")?.textContent).toBe("Answering")
    expect(host.textContent).toContain("Say “stop” to interrupt.")
    expect(host.querySelector(".drive-wait")?.textContent).toBe("1 approval waits until you’re parked")
    expect(button("Mute")).toBeUndefined()
    await act(async () => button("Stop")!.click())
    expect(onStop).toHaveBeenCalledTimes(1)
    await act(async () => root.render(<Driving state="listening" workspace="Acme Inc." waiting={0} muted onMute={() => {}} onEnd={() => {}} />))
    expect(button("Mute")!.getAttribute("aria-pressed")).toBe("true")
    expect(host.textContent).toContain("Muted. Gravitre can't hear you.")
    expect(host.querySelector(".drive-wait")).toBeNull()
  })

  it("paused: says saved only when Core confirmed it; Resume and End", async () => {
    const onResume = vi.fn()
    await act(async () => root.render(<Driving state="paused" workspace="Acme Inc." waiting={null} onResume={onResume} onEnd={() => {}} />))
    expect(host.querySelector(".drive-h")?.textContent).toBe("Paused")
    expect(host.textContent).toContain("A call came in.")
    expect(host.textContent).not.toContain("saved")
    expect(host.querySelector(".drive-wait")).toBeNull()
    await act(async () => button("Resume")!.click())
    expect(onResume).toHaveBeenCalledTimes(1)
    expect(button("End")).toBeDefined()
    await act(async () => root.render(<Driving state="paused" workspace={null} waiting={2} saved onResume={() => {}} onEnd={() => {}} />))
    expect(host.querySelector(".drive-h")?.textContent).toBe("Paused and saved")
    expect(host.textContent).toContain("A call came in. Your conversation is saved in Ask.")
    expect(host.querySelector(".drive-pill")?.textContent).toBe("Driving")
  })

  it("copy helpers", () => {
    expect(waitingLine(null)).toBeNull()
    expect(waitingLine(0)).toBeNull()
    expect(waitingLine(Number.NaN)).toBeNull()
    expect(waitingLine(5)).toBe("5 approvals wait until you’re parked")
    expect(drivingHeading("paused", false)).toBe("Paused")
    expect(drivingSub("paused", { reason: "audio" })).toBe("Another app is using the audio.")
  })

  it("is not reachable from the app and never starts the microphone until the hands-free contract exists", () => {
    const src = import.meta.glob(["../App.tsx", "../screens/Driving.tsx"], { query: "?raw", import: "default", eager: true }) as Record<string, string>
    expect(src["../App.tsx"]).toBeTruthy()
    expect(src["../App.tsx"]).not.toMatch(/Driving/)
    expect(src["../screens/Driving.tsx"]).not.toMatch(/getUserMedia|MediaRecorder|speechSynthesis/)
  })
})
