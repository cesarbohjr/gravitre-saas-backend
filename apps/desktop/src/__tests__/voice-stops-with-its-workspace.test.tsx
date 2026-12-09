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
 * Voice talks to Core in several steps: hear (stt), start a conversation, ask (chat), speak (tts).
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
  vi.stubGlobal("MediaRecorder", FakeRecorder)
  vi.stubGlobal("Audio", FakeAudio)
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) },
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

const settle = () => act(async () => void (await new Promise((r) => setTimeout(r, 30))))
const after = (path: string) => calls.filter((c) => c.path === path)

describe("Voice stops with the workspace it started in", () => {
  it("control: one turn in one workspace hears, asks, answers and speaks", async () => {
    const { root, orb } = await mount()
    await act(async () => orb().click())
    await act(async () => orb().click())
    await vi.waitFor(() => expect(played).toEqual(["blob:answer"]))
    expect(after("/api/assistant/chat").map((c) => c.org)).toEqual(["org_a"])
    await act(async () => root.unmount())
  })

  it("a recording in progress when the workspace switches is never sent anywhere", async () => {
    const { root, orb } = await mount()
    await act(async () => orb().click())
    await act(async () => store!.switchWorkspace("org_b"))
    await settle()
    expect(after("/api/voice/stt")).toEqual([])
    expect(after("/api/assistant/chat")).toEqual([])
    await act(async () => root.unmount())
  })

  it("what workspace A heard is not asked in workspace B after a switch", async () => {
    gate.add("/api/voice/stt")
    const { root, orb } = await mount()
    await act(async () => orb().click())
    await act(async () => orb().click())
    await vi.waitFor(() => expect(hold["/api/voice/stt"]).toBeTypeOf("function"))
    await act(async () => store!.switchWorkspace("org_b"))
    await act(async () => hold["/api/voice/stt"]!())
    await settle()
    expect(after("/api/conversations")).toEqual([])
    expect(after("/api/assistant/chat")).toEqual([])
    expect(played).toEqual([])
    await act(async () => root.unmount())
  })

  it("ending Voice while the answer is on its way: no transcript line, no sound", async () => {
    gate.add("/api/assistant/chat")
    const turns: VoiceTurn[] = []
    const { host, root, orb } = await mount({ stage: true, onTurn: (t) => turns.push(t) })
    await act(async () => orb().click())
    await act(async () => orb().click())
    await vi.waitFor(() => expect(hold["/api/assistant/chat"]).toBeTypeOf("function"))
    await act(async () => host.querySelector<HTMLButtonElement>("button[aria-label='End voice']")!.click())
    await act(async () => hold["/api/assistant/chat"]!())
    await settle()
    expect(turns.map((t) => t.who)).toEqual(["you"])
    expect(after("/api/voice/tts")).toEqual([])
    expect(played).toEqual([])
    await act(async () => root.unmount())
  })

  it("signing out while the answer is being voiced: nothing plays", async () => {
    gate.add("/api/voice/tts")
    const { root, orb } = await mount()
    await act(async () => orb().click())
    await act(async () => orb().click())
    await vi.waitFor(() => expect(hold["/api/voice/tts"]).toBeTypeOf("function"))
    await act(async () => store!.signOut())
    await act(async () => hold["/api/voice/tts"]!())
    await settle()
    expect(played).toEqual([])
    await act(async () => root.unmount())
  })
})
