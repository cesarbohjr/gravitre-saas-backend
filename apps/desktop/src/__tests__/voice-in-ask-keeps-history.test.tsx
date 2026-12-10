// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { StoreProvider, useStore } from "../store"
import { Ask } from "../views/Ask"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/**
 * Switching to voice inside an open conversation continues it: the first spoken turn carries the
 * conversation's earlier messages, as a typed message would, and later turns add to them.
 */

const session: DesktopSession = {
  accessToken: "t",
  refreshToken: "r",
  expiresAt: null,
  orgId: "org_a",
  environment: "production",
  apiBase: "https://api.gravitre.app",
  appBase: "https://gravitre.app",
}
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })
const now = new Date().toISOString()
type Sent = { conversation_id?: string; messages?: { role: string; parts: { text: string }[] }[] }
let chats: Sent[]

class FakeRecorder {
  static isTypeSupported = () => true
  state = "inactive"
  mimeType = "audio/webm"
  ondataavailable: ((e: { data: Blob }) => void) | null = null
  onstop: (() => void) | null = null
  start() { this.state = "recording" }
  stop() {
    this.state = "inactive"
    this.ondataavailable?.({ data: new Blob([new Uint8Array(4000)]) })
    setTimeout(() => this.onstop?.(), 0)
  }
}
class FakeAudio {
  src: string
  onended: (() => void) | null = null
  constructor(src: string) { this.src = src }
  play() { return Promise.resolve() }
  pause() {}
}

beforeEach(() => {
  chats = []
  Element.prototype.scrollTo = () => {}
  vi.stubGlobal("MediaRecorder", FakeRecorder)
  vi.stubGlobal("Audio", FakeAudio)
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) } })
  URL.createObjectURL = () => "blob:answer"
  URL.revokeObjectURL = () => {}
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = new URL(url).pathname
      if (path === "/api/conversations")
        return json({ conversations: [{ id: "c1", title: "Renewals", preview: "Hi", surface: "desktop", created_at: now, updated_at: now, message_count: 2 }] })
      if (path === "/api/conversations/c1/messages")
        return json({ messages: [{ id: "m1", role: "user", content: "Which renewals are due?" }, { id: "m2", role: "assistant", content: "Acme, on Friday." }] })
      if (path === "/api/voice/status") return json({ tts_enabled: true, stt_enabled: true })
      if (path === "/api/voice/stt") return json({ transcript: "Move it to Monday" })
      if (path === "/api/assistant/chat") {
        chats.push(JSON.parse(String(init?.body)))
        return json({ reply: "Moved." })
      }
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
  document.body.innerHTML = ""
})

let store: ReturnType<typeof useStore> | null = null
function Shell() {
  store = useStore()
  return store.nav.view === "ask" ? <Ask /> : null
}
const settle = () => act(async () => void (await new Promise((r) => setTimeout(r, 30))))
/** What Core is sent: the history, then this turn's question last. */
const texts = (c: Sent) => (c.messages ?? []).map((m) => m.parts.map((p) => p.text).join(""))

it("the first spoken turn in an open conversation carries its earlier messages", async () => {
  const host = document.createElement("div")
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () =>
    root.render(
      <StoreProvider session={session} onSession={() => {}}>
        <Shell />
      </StoreProvider>,
    ),
  )
  await act(async () => store!.go("ask"))
  await settle()
  const row = [...host.querySelectorAll<HTMLButtonElement>("button.cv")].find((b) => b.textContent?.includes("Renewals"))
  await act(async () => row!.click())
  await settle()
  const voice = [...host.querySelectorAll<HTMLButtonElement>(".mode button")].find((b) => b.textContent?.includes("Voice"))
  await act(async () => voice!.click())
  const orb = () => host.querySelector<HTMLButtonElement>("button[class*='orb']")!
  await vi.waitFor(() => expect(orb()?.disabled).toBe(false))
  await act(async () => orb().click())
  await act(async () => orb().click())
  await settle()
  expect(chats).toHaveLength(1)
  expect(chats[0].conversation_id).toBe("c1")
  expect(texts(chats[0])).toEqual(["Which renewals are due?", "Acme, on Friday.", "Move it to Monday"])

  // The next spoken turn adds the first one, once.
  await vi.waitFor(() => expect(orb()?.disabled).toBe(false))
  await act(async () => orb().click())
  await act(async () => orb().click())
  await settle()
  expect(texts(chats[1])).toEqual(["Which renewals are due?", "Acme, on Friday.", "Move it to Monday", "Moved.", "Move it to Monday"])
  await act(async () => root.unmount())
})
