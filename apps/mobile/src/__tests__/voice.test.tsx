// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError } from "@companion/api"
import { App } from "../App"
import { createSessionKeeper } from "../lib/session-keeper"
import type { SecureStore } from "../lib/secure-store"
import { switchWorkspaceTo } from "./helpers/switch-workspace"
import { Voice, voiceNotContinued, VOICE_MIC_BLOCKED, VOICE_MIC_LOST, VOICE_NOT_PLAYED, VOICE_OFFLINE, VOICE_TOO_SHORT, VOICE_UNCONFIRMED } from "../screens/Voice"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let recorded = 4000
let played: string[]
let micStopped: number
let recorders: FakeRecorder[]
let tracks: FakeTrack[]

/** A microphone track the phone can take away: `end()` fires `ended` like the OS revoking it. */
class FakeTrack extends EventTarget {
  stopped = false
  stop() { this.stopped = true; micStopped++ }
  end() { this.dispatchEvent(new Event("ended")) }
}

class FakeRecorder {
  static isTypeSupported = (t: string) => t === "audio/mp4"
  state = "inactive"
  mimeType: string
  ondataavailable: ((e: { data: Blob }) => void) | null = null
  onstop: (() => void) | null = null
  constructor(_s: unknown, opts?: { mimeType?: string }) {
    this.mimeType = opts?.mimeType ?? ""
    recorders.push(this)
  }
  start() { this.state = "recording" }
  stop() {
    this.state = "inactive"
    const data = new Blob([new Uint8Array(recorded)])
    // Like a real recorder, events reach whatever handler is set when they're delivered.
    const deliver = () => {
      this.ondataavailable?.({ data })
      this.onstop?.()
    }
    if (holdEvents) queued.push(deliver)
    else {
      this.ondataavailable?.({ data })
      setTimeout(() => this.onstop?.(), 0)
    }
  }
}
/** When set, a stopped recorder's dataavailable/stop events wait in `queued` until the test delivers them. */
let holdEvents = false
let queued: Array<() => void> = []

class FakeAudio {
  src: string
  onended: (() => void) | null = null
  constructor(src: string) { this.src = src }
  play() { played.push(this.src); return Promise.resolve() }
  pause() {}
}

function fakeApi(over: Partial<Record<string, unknown>> = {}) {
  return {
    voiceStatus: vi.fn(async () => ({ enabled: true, reason: null })),
    transcribe: vi.fn(async () => "Chase the overdue invoices"),
    createConversation: vi.fn(async (title: string) => ({ id: "v1", title, preview: null, updatedAt: null, createdAt: null, messageCount: 0, surface: null })),
    chat: vi.fn(async () => ({ text: "On it.", sources: null, pendingTask: null })),
    speak: vi.fn(async () => new Blob(["mp3"], { type: "audio/mpeg" })),
    messages: vi.fn(async (): Promise<unknown[]> => []),
    ...over,
  }
}

describe("Voice on the phone", () => {
  let host: HTMLDivElement
  let root: Root
  let current = true
  let getUserMedia: ReturnType<typeof vi.fn>
  beforeEach(() => {
    current = true
    recorded = 4000
    played = []
    micStopped = 0
    recorders = []
    holdEvents = false
    queued = []
    host = document.createElement("div")
    document.body.append(host)
    root = createRoot(host)
    vi.stubGlobal("MediaRecorder", FakeRecorder)
    vi.stubGlobal("Audio", FakeAudio)
    tracks = []
    getUserMedia = vi.fn(async () => {
      const track = new FakeTrack()
      tracks.push(track)
      return { getTracks: () => [track] }
    })
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia } })
    URL.createObjectURL = () => "blob:answer"
    URL.revokeObjectURL = () => {}
  })
  afterEach(() => {
    act(() => root.unmount())
    host.remove()
    vi.unstubAllGlobals()
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" })
  })
  const flush = () => act(async () => { for (let i = 0; i < 4; i++) await new Promise((r) => setTimeout(r, 0)) })
  const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes(text)) as HTMLButtonElement | undefined
  const render = async (api: ReturnType<typeof fakeApi>, opts: { online?: boolean; openApprovals?: () => void; continuing?: { id: string; title: string } } = {}) => {
    await act(async () => root.render(<Voice api={api as never} stillCurrent={() => current} openApprovals={opts.openApprovals ?? (() => {})} initiallyOnline={opts.online ?? true} continuing={opts.continuing} />))
    await flush()
  }
  const talk = async () => { await act(async () => button("Talk")!.click()); await flush() }
  const send = async () => { await act(async () => button("Send")!.click()); await flush() }

  it("says why when Voice is off, and offers no Talk button", async () => {
    await render(fakeApi({ voiceStatus: vi.fn(async () => ({ enabled: false, reason: "Voice is turned off for this workspace or your seat." })) }))
    expect(host.textContent).toContain("Voice is turned off for this workspace or your seat.")
    expect(button("Talk")).toBeUndefined()
  })

  it("hears, asks once in a new conversation with no surface, writes and speaks the answer; the next turn continues it", async () => {
    const api = fakeApi()
    await render(api)
    await talk()
    expect(getUserMedia).toHaveBeenCalledWith({ audio: true })
    expect(recorders[0].mimeType).toBe("audio/mp4")
    await send()
    expect(api.transcribe).toHaveBeenCalledTimes(1)
    expect(api.createConversation).toHaveBeenCalledWith("Chase the overdue invoices", null)
    expect(api.chat).toHaveBeenCalledTimes(1)
    expect((api.chat.mock.calls[0] as unknown[])[0]).toMatchObject({ message: "Chase the overdue invoices", conversationId: "v1", spoken: true, history: [] })
    expect(api.speak).toHaveBeenCalledWith("On it.")
    expect(played).toEqual(["blob:answer"])
    expect(host.textContent).toContain("Chase the overdue invoices")
    expect(host.textContent).toContain("On it.")
    expect(micStopped).toBe(1)

    await act(async () => button("Talk again")!.click())
    await flush()
    await send()
    expect(api.createConversation).toHaveBeenCalledTimes(1)
    expect(api.transcribe).toHaveBeenLastCalledWith(expect.any(Blob), "v1")
    expect((api.chat.mock.calls[1] as unknown[])[0]).toMatchObject({ conversationId: "v1", history: [{ role: "user", text: "Chase the overdue invoices" }, { role: "assistant", text: "On it." }] })
  })

  it("continues an Ask conversation: no new conversation, its id and recent history go with the first turn", async () => {
    const rows = Array.from({ length: 24 }, (_, i) => ({ id: `m${i}`, role: i % 2 ? "assistant" : "user", content: `line ${i}` }))
    const api = fakeApi({ messages: vi.fn(async () => rows) })
    await render(api, { continuing: { id: "c9", title: "Invoices" } })
    expect(api.messages).toHaveBeenCalledWith("c9")
    expect(host.textContent).toContain('Continuing "Invoices"')
    await talk()
    await send()
    expect(api.transcribe).toHaveBeenCalledWith(expect.any(Blob), "c9")
    expect(api.createConversation).not.toHaveBeenCalled()
    const sent = (api.chat.mock.calls[0] as unknown[])[0] as { conversationId: string; history: { text: string }[] }
    expect(sent.conversationId).toBe("c9")
    expect(sent.history).toHaveLength(20)
    expect(sent.history[0].text).toBe("line 4")
    expect(sent.history[19].text).toBe("line 23")
  })

  it("can't talk until the conversation is read", async () => {
    let finish: (rows: unknown[]) => void = () => {}
    const api = fakeApi({ messages: vi.fn(() => new Promise((r) => (finish = r))) })
    await render(api, { continuing: { id: "c9", title: "Invoices" } })
    expect(button("Checking…")?.disabled).toBe(true)
    await act(async () => finish([]))
    await flush()
    expect(button("Talk")?.disabled).toBe(false)
  })

  it("if the conversation can't be read, says so and starts a new one instead of adding to it blind", async () => {
    const api = fakeApi({ messages: vi.fn(async () => { throw new ApiError("Not found", 404) }) })
    await render(api, { continuing: { id: "c9", title: "Invoices" } })
    expect(host.textContent).toContain(voiceNotContinued("Invoices"))
    await talk()
    await send()
    expect(api.transcribe).toHaveBeenCalledWith(expect.any(Blob), null)
    expect(api.createConversation).toHaveBeenCalledTimes(1)
    expect((api.chat.mock.calls[0] as unknown[])[0]).toMatchObject({ conversationId: "v1", history: [] })
  })

  it("a recording that is too short is not sent", async () => {
    recorded = 100
    const api = fakeApi()
    await render(api)
    await talk()
    await send()
    expect(api.transcribe).not.toHaveBeenCalled()
    expect(host.textContent).toContain(VOICE_TOO_SHORT)
  })

  it("offline, the microphone isn't opened and nothing is sent", async () => {
    const api = fakeApi()
    await render(api, { online: false })
    await talk()
    expect(getUserMedia).not.toHaveBeenCalled()
    expect(api.transcribe).not.toHaveBeenCalled()
    expect(host.textContent).toContain(VOICE_OFFLINE)
  })

  it("a blocked microphone says how to allow it, records and sends nothing, and a later allowed tap listens", async () => {
    getUserMedia.mockRejectedValueOnce(Object.assign(new Error("denied"), { name: "NotAllowedError" }))
    const api = fakeApi()
    await render(api)
    await talk()
    expect(host.textContent).toContain(VOICE_MIC_BLOCKED)
    expect(host.textContent).not.toContain("Listening")
    expect(button("Send")).toBeUndefined()
    expect(button("Talk")).toBeDefined()
    expect(recorders).toHaveLength(0)
    expect(api.transcribe).not.toHaveBeenCalled()
    expect(api.chat).not.toHaveBeenCalled()

    // Allowed now: the next tap opens the microphone and listens.
    await talk()
    expect(getUserMedia).toHaveBeenCalledTimes(2)
    expect(host.textContent).toContain("Listening")
    expect(host.textContent).not.toContain(VOICE_MIC_BLOCKED)
    expect(recorders).toHaveLength(1)
    expect(recorders[0].state).toBe("recording")
    expect(api.transcribe).not.toHaveBeenCalled()
  })

  it("the microphone taken away mid-recording: stops listening at once, sends nothing, and Talk works again; a late end from an older capture can't stop a newer one", async () => {
    const api = fakeApi()
    await render(api)
    await talk()
    expect(host.textContent).toContain("Listening")
    await act(async () => tracks[0].end())
    expect(host.textContent).not.toContain("Listening")
    expect(host.textContent).toContain(VOICE_MIC_LOST)
    expect(recorders[0].state).toBe("inactive")
    expect(tracks[0].stopped).toBe(true)
    expect(button("Send")).toBeUndefined()
    await flush()
    expect(api.transcribe).not.toHaveBeenCalled()
    expect(api.chat).not.toHaveBeenCalled()
    expect(played).toEqual([])

    // A new capture starts cleanly; the first capture's track ending again doesn't touch it.
    await talk()
    expect(host.textContent).toContain("Listening")
    expect(host.textContent).not.toContain(VOICE_MIC_LOST)
    await act(async () => tracks[0].end())
    expect(host.textContent).toContain("Listening")
    expect(recorders[1].state).toBe("recording")
    expect(tracks[1].stopped).toBe(false)
    await send()
    expect(api.transcribe).toHaveBeenCalledTimes(1)
    expect(api.chat).toHaveBeenCalledTimes(1)
  })

  it("no answer: says it may have arrived, never asks again, plays nothing", async () => {
    for (const failure of [new TypeError("Failed to fetch"), new ApiError("Bad gateway", 502)]) {
      played = []
      const api = fakeApi({ chat: vi.fn(async () => { throw failure }) })
      await render(api)
      await talk()
      await send()
      expect(api.chat).toHaveBeenCalledTimes(1)
      expect(api.speak).not.toHaveBeenCalled()
      expect(played).toEqual([])
      expect(host.textContent).toContain(VOICE_UNCONFIRMED)
      await act(async () => root.unmount())
      root = createRoot(host)
    }
  })

  it("a refusal shows Core's own words", async () => {
    await render(fakeApi({ chat: vi.fn(async () => { throw new ApiError("Your seat can't start work in this workspace.", 403) }) }))
    await talk()
    await send()
    expect(host.textContent).toContain("Your seat can't start work in this workspace.")
    expect(host.textContent).not.toContain(VOICE_UNCONFIRMED)
  })

  it("an answer waiting on approval points to Approvals", async () => {
    const openApprovals = vi.fn()
    await render(fakeApi({ chat: vi.fn(async () => ({ text: "", sources: null, pendingTask: { title: "Refund $40", status: "pending", steps: [] } })) }), { openApprovals })
    await talk()
    await send()
    expect(host.textContent).toContain("Waiting for approval: Refund $40")
    await act(async () => button("Open Approvals")!.click())
    expect(openApprovals).toHaveBeenCalledTimes(1)
  })

  it("the answer is still written when it can't be played", async () => {
    await render(fakeApi({ speak: vi.fn(async () => { throw new ApiError("Couldn't play the answer", 502) }) }))
    await talk()
    await send()
    expect(host.textContent).toContain("On it.")
    expect(host.textContent).toContain(VOICE_NOT_PLAYED)
    expect(played).toEqual([])
  })

  it("after a workspace switch, a late transcript asks nothing and adds no line", async () => {
    let heard!: (t: string) => void
    const api = fakeApi({ transcribe: vi.fn(() => new Promise<string>((r) => { heard = r })) })
    await render(api)
    await talk()
    await send()
    current = false
    await act(async () => heard("Pay the contractor"))
    await flush()
    expect(api.createConversation).not.toHaveBeenCalled()
    expect(api.chat).not.toHaveBeenCalled()
    expect(host.textContent).not.toContain("Pay the contractor")
  })

  it("leaving Voice drops a late answer: nothing is spoken", async () => {
    let reply!: (r: unknown) => void
    const api = fakeApi({ chat: vi.fn(() => new Promise((r) => { reply = r })) })
    await render(api)
    await talk()
    await send()
    await act(async () => root.unmount())
    root = createRoot(host)
    await act(async () => reply({ text: "Late.", sources: null, pendingTask: null }))
    await flush()
    expect(api.speak).not.toHaveBeenCalled()
    expect(played).toEqual([])
  })

  it("late recorder events from a discarded capture can't stop, feed or send a newer capture", async () => {
    const api = fakeApi()
    await render(api)
    // Capture A: 3000 bytes, then discarded unsent by going to the background, its events still queued.
    recorded = 3000
    holdEvents = true
    await talk()
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" })
    await act(async () => document.dispatchEvent(new Event("visibilitychange")))
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" })
    await flush()
    expect(queued).toHaveLength(1)

    // Capture B starts, then A's late dataavailable and stop arrive.
    recorded = 5000
    await talk()
    expect(host.textContent).toContain("Listening")
    await act(async () => queued.shift()!())
    await flush()
    expect(tracks[1].stopped).toBe(false)
    expect(recorders[1].state).toBe("recording")
    expect(host.textContent).toContain("Listening")
    expect(api.transcribe).not.toHaveBeenCalled()

    // Control: B completes normally and sends only its own audio.
    holdEvents = false
    await send()
    expect(api.transcribe).toHaveBeenCalledTimes(1)
    expect(((api.transcribe.mock.calls[0] as unknown[])[0] as Blob).size).toBe(5000)
    expect(api.chat).toHaveBeenCalledTimes(1)
    expect(tracks[1].stopped).toBe(true)
  })

  /** Holds the next microphone permission request until the test answers it with a fake stream. */
  const holdPermission = () => {
    let grant!: () => Promise<void>
    getUserMedia.mockImplementationOnce(() => new Promise((resolve) => {
      grant = async () => {
        const track = new FakeTrack()
        tracks.push(track)
        await act(async () => resolve({ getTracks: () => [track] }))
        await flush()
      }
    }))
    return () => grant()
  }

  it("permission that arrives after leaving Talk or switching workspace frees the microphone and starts nothing", async () => {
    // Leaving Talk while the permission prompt is up.
    const api = fakeApi()
    await render(api)
    let grant = holdPermission()
    await talk()
    await act(async () => root.unmount())
    root = createRoot(host)
    await grant()
    expect(tracks[0].stopped).toBe(true)
    expect(recorders).toHaveLength(0)
    expect(api.transcribe).not.toHaveBeenCalled()

    // Switching workspace while the permission prompt is up.
    const api2 = fakeApi()
    await render(api2)
    grant = holdPermission()
    await talk()
    current = false
    await grant()
    expect(tracks[1].stopped).toBe(true)
    expect(recorders).toHaveLength(0)
    expect(host.textContent).not.toContain("Listening")
    expect(button("Send")).toBeUndefined()
    expect(api2.transcribe).not.toHaveBeenCalled()
    expect(api2.chat).not.toHaveBeenCalled()
  })

  it("permission that arrives while Talk is still current starts listening", async () => {
    const api = fakeApi()
    await render(api)
    const grant = holdPermission()
    await talk()
    expect(host.textContent).not.toContain("Listening")
    await grant()
    expect(tracks[0].stopped).toBe(false)
    expect(recorders).toHaveLength(1)
    expect(recorders[0].state).toBe("recording")
    expect(host.textContent).toContain("Listening")
    await send()
    expect(api.transcribe).toHaveBeenCalledTimes(1)
  })

  it("going to the background drops the recording unsent and frees the microphone", async () => {
    const api = fakeApi()
    await render(api)
    await talk()
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" })
    await act(async () => document.dispatchEvent(new Event("visibilitychange")))
    await flush()
    expect(api.transcribe).not.toHaveBeenCalled()
    expect(micStopped).toBeGreaterThan(0)
    expect(button("Talk")).toBeDefined()
  })
})

describe("Talk in the app", () => {
  it("is reached from Ask, reads Voice for the signed-in workspace, and starts over after a switch", async () => {
    const host = document.createElement("div"); document.body.append(host); const root = createRoot(host)
    const seen: Array<{ path: string; org: string | null }> = []
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      const path = new URL(url).pathname
      const org = new Headers(init.headers).get("x-org-id")
      seen.push({ path, org })
      if (path === "/api/auth/me") return Response.json({ organizations: [{ id: "org-a", name: "Acme" }, { id: "org-b", name: "Beta" }] })
      if (path === "/api/voice/status") return org === "org-a" ? new Response("{}", { status: 403 }) : Response.json({ tts_enabled: true, stt_enabled: true })
      if (path === "/api/conversations") return Response.json({ conversations: [] })
      return Response.json({ approvals: [] })
    }))
    const values = new Map([["session", JSON.stringify({ accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org-a", environment: "production", apiBase: "https://gravitre-saas-backend-production.up.railway.app", appBase: "https://gravitre.app" })]])
    const store: SecureStore = { kind: "native", async get(n) { return values.get(n) ?? null }, async set(n, v) { values.set(n, v) }, async delete(n) { values.delete(n) } }
    const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    await act(async () => root.render(<App keeper={createSessionKeeper(store)} openWeb={async () => true} listenForLinks={() => () => {}} />))
    await flush(); await flush()
    const find = (sel: string, text: string) => [...host.querySelectorAll(sel)].find((b) => b.textContent === text) as HTMLButtonElement
    await act(async () => find("nav button", "Ask").click())
    await flush()
    await act(async () => find(".glass-acts button", "Talk").click())
    await flush()
    expect(host.textContent).toContain("Voice is turned off for this workspace or your seat.")
    expect(seen.filter((s) => s.path === "/api/voice/status").map((s) => s.org)).toEqual(["org-a"])

    await switchWorkspaceTo(host, "org-b")
    await flush(); await flush()
    expect(host.textContent).not.toContain("Voice is turned off")
    expect(seen.filter((s) => s.path === "/api/voice/status").map((s) => s.org)).toEqual(["org-a", "org-b"])
    expect(host.querySelector('section[aria-label="Talk"]')).not.toBeNull()
    act(() => root.unmount()); host.remove(); vi.unstubAllGlobals()
  })
  it("continues an Ask conversation by talking in its own workspace, and never carries it into another", async () => {
    const host = document.createElement("div"); document.body.append(host); const root = createRoot(host)
    const seen: Array<{ path: string; org: string | null }> = []
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      const path = new URL(url).pathname
      const org = new Headers(init.headers).get("x-org-id")
      seen.push({ path, org })
      if (path === "/api/auth/me") return Response.json({ organizations: [{ id: "org-a", name: "Acme" }, { id: "org-b", name: "Beta" }] })
      if (path === "/api/voice/status") return Response.json({ tts_enabled: true, stt_enabled: true })
      if (path === "/api/conversations") return Response.json({ conversations: org === "org-a" ? [{ id: "c9", title: "Invoices" }] : [] })
      if (path === "/api/conversations/c9/messages") return Response.json({ messages: [{ id: "m1", role: "user", content: "Who is overdue?" }, { id: "m2", role: "assistant", content: "Three customers." }] })
      return Response.json({ approvals: [] })
    }))
    const values = new Map([["session", JSON.stringify({ accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org-a", environment: "production", apiBase: "https://gravitre-saas-backend-production.up.railway.app", appBase: "https://gravitre.app" })]])
    const store: SecureStore = { kind: "native", async get(n) { return values.get(n) ?? null }, async set(n, v) { values.set(n, v) }, async delete(n) { values.delete(n) } }
    const flush = () => act(async () => { for (let i = 0; i < 3; i++) await new Promise((r) => setTimeout(r, 0)) })
    await act(async () => root.render(<App keeper={createSessionKeeper(store)} openWeb={async () => true} listenForLinks={() => () => {}} />))
    await flush(); await flush()
    const find = (sel: string, text: string) => [...host.querySelectorAll(sel)].find((b) => b.textContent?.includes(text)) as HTMLButtonElement
    await act(async () => find("nav button", "Ask").click())
    await flush()
    await act(async () => find("button.conv", "Invoices").click())
    await flush()
    await act(async () => find("button", "Continue by talking").click())
    await flush()
    expect(host.querySelector('section[aria-label="Talk"]')).not.toBeNull()
    expect(host.textContent).toContain('Continuing "Invoices"')
    expect(seen.filter((s) => s.path === "/api/conversations/c9/messages").map((s) => s.org)).toEqual(["org-a", "org-a"])

    await switchWorkspaceTo(host, "org-b")
    await flush(); await flush()
    expect(host.textContent).not.toContain("Continuing")
    expect(seen.filter((s) => s.path === "/api/conversations/c9/messages" && s.org === "org-b")).toEqual([])

    // Back in the first workspace, Talk starts a new conversation: the hand-off isn't kept across a switch.
    await switchWorkspaceTo(host, "org-a")
    await flush(); await flush()
    expect(host.textContent).not.toContain("Continuing")
    act(() => root.unmount()); host.remove(); vi.unstubAllGlobals()
  })
})
