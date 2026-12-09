// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { StoreProvider, useStore } from "../store"
import { Voice, VoiceStage } from "../views/Voice"
import type { VoiceTurn } from "../components/useVoice"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/**
 * Microphone recovery. (Harness shared with voice-stops-with-its-workspace.) Voice talks to Core in several steps: hear (stt), start a conversation, ask (chat), speak (tts).
 * A step that comes back after the person ended Voice, switched workspace or signed out must not
 * start the next step, add to the transcript or play sound. The requests go out with whatever
 * session is current, so a late step would otherwise run in the workspace switched to.
 */

const sessionA: DesktopSession = {
  accessToken: "t",
  refreshToken: "r",
  expiresAt: null,
  orgId: "org_a",
  environment: "production",
  apiBase: "https://api.gravitre.app",
  appBase: "https://gravitre.app",
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })

type Call = { path: string; org: string | null }
let calls: Call[]
let hold: Record<string, (() => void) | undefined>
let gate: Set<string>
let played: string[]
let micError: string | null = null
let asked: MediaStreamConstraints[] = []

class FakeRecorder {
  static isTypeSupported = () => true
  state = "inactive"
  mimeType = "audio/webm"
  ondataavailable: ((e: { data: Blob }) => void) | null = null
  onstop: (() => void) | null = null
  start() {
    this.state = "recording"
  }
  stop() {
    this.state = "inactive"
    this.ondataavailable?.({ data: new Blob([new Uint8Array(4000)]) })
    // Like the browser, onstop fires later than stop().
    setTimeout(() => this.onstop?.(), 0)
  }
}

class FakeAudio {
  src: string
  onended: (() => void) | null = null
  constructor(src: string) {
    this.src = src
  }
  play() {
    played.push(this.src)
    return Promise.resolve()
  }
  pause() {}
}

beforeEach(() => {
  calls = []
  hold = {}
  gate = new Set()
  played = []
  micError = null
  asked = []
  vi.stubGlobal("MediaRecorder", FakeRecorder)
  vi.stubGlobal("Audio", FakeAudio)
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: async (c: MediaStreamConstraints) => {
      asked.push(c)
      if (micError) throw new DOMException("mic", micError)
      return { getTracks: () => [{ stop() {} }] }
    } },
  })
  URL.createObjectURL = () => "blob:answer"
  URL.revokeObjectURL = () => {}
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = new URL(url).pathname
      const org = new Headers(init?.headers).get("x-org-id")
      calls.push({ path, org })
      if (gate.has(path)) await new Promise<void>((r) => (hold[path] = r))
      if (path === "/api/voice/status") return json({ tts_enabled: true, stt_enabled: true })
      if (path === "/api/voice/stt") return json({ transcript: "Move the renewal to Friday" })
      if (path === "/api/conversations") return json({ id: `conv_${org}`, title: "Move the renewal" })
      if (path === "/api/assistant/chat") return json({ reply: `Answer from ${org}` })
      if (path === "/api/voice/tts") return new Response(new Blob(["mp3"]), { status: 200, headers: { "content-type": "audio/mpeg" } })
      if (path === "/api/agents") return json({ agents: [] })
      if (path === "/api/approvals") return json({ approvals: [] })
      return json({})
    }),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

let store: ReturnType<typeof useStore> | null = null
function Shell({ stage, onTurn }: { stage?: boolean; onTurn?: (t: VoiceTurn) => void }) {
  store = useStore()
  if (stage) return <VoiceStage conversationId={null} onConversation={() => {}} onTurn={onTurn ?? (() => {})} onClose={() => {}} lastLine="" />
  // As in the app: a workspace switch goes home, which closes the Voice view.
  return store.nav.view === "voice" ? <Voice /> : null
}

async function mount(opts: { stage?: boolean; onTurn?: (t: VoiceTurn) => void } = {}) {
  const host = document.createElement("div")
  document.body.appendChild(host)
  const root: Root = createRoot(host)
  let session = sessionA
  const render = () =>
    root.render(
      <StoreProvider
        session={session}
        onSession={(next) => {
          if (next) session = next
          render()
        }}
      >
        <Shell {...opts} />
      </StoreProvider>,
    )
  await act(async () => render())
  if (!opts.stage) await act(async () => store!.go("voice"))
  const orb = () => host.querySelector<HTMLButtonElement>("button.orb, button[class*='orb']")!
  await vi.waitFor(() => expect(orb()?.disabled).toBe(false))
  return { host, root, orb }
}


const status = (host: HTMLElement) => host.textContent ?? ""

describe("Voice: the microphone problem is named, in place, with the right fix", () => {
  it("control: the chosen microphone works and Voice listens", async () => {
    localStorage.setItem("gravitre.desktop.prefs", JSON.stringify({ micId: "usb-headset" }))
    const { host, root, orb } = await mount()
    await act(async () => orb().click())
    expect(asked[0]).toEqual({ audio: { deviceId: { exact: "usb-headset" } } })
    expect(status(host)).not.toContain("microphone")
    await act(async () => root.unmount())
  })

  it("the chosen microphone was unplugged: says so and points to Settings, not to system permissions", async () => {
    localStorage.setItem("gravitre.desktop.prefs", JSON.stringify({ micId: "usb-headset" }))
    micError = "OverconstrainedError"
    const { host, root, orb } = await mount()
    await act(async () => orb().click())
    expect(status(host)).toContain("The microphone chosen in Settings isn't connected. Choose another one there, or plug it back in.")
    expect(status(host)).not.toContain("Allow it in your system settings")
    expect(asked).toHaveLength(1) // never records from a microphone the person didn't choose
    await act(async () => root.unmount())
  })

  it("permission refused: said in place, where a screen reader finds it", async () => {
    micError = "NotAllowedError"
    const { host, root, orb } = await mount()
    await act(async () => orb().click())
    expect(status(host)).toContain("Gravitre can't use the microphone. Allow it in your system settings.")
    await act(async () => root.unmount())
  })

  it("no microphone at all, or one held by another app, each get their own fix", async () => {
    micError = "NotFoundError"
    let m = await mount()
    await act(async () => m.orb().click())
    expect(status(m.host)).toContain("No microphone found. Connect one, then tap the orb again.")
    await act(async () => m.root.unmount())
    micError = "NotReadableError"
    m = await mount()
    await act(async () => m.orb().click())
    expect(status(m.host)).toContain("Another app is using the microphone. Close it, then tap the orb again.")
    await act(async () => m.root.unmount())
  })
})
