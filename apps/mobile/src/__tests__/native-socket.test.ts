import { describe, expect, it, vi } from "vitest"
import { isApprovedVoiceUrl, nativeOpenSocket, type NativeBridge } from "../lib/native-socket"
import { PRODUCTION_PROFILE } from "../lib/profile"
import { startDrivingSession } from "../lib/driving-session"

type Ev = { kind: "open" } | { kind: "message"; text: string } | { kind: "close"; code: number; reason: string }

/** The native socket as the page sees it; the test decides when the open answers. */
function fakeNative(opts: { refuse?: boolean } = {}) {
  const calls: Array<{ cmd: string; args: Record<string, unknown> }> = []
  let channel: { onmessage: ((e: Ev) => void) | null } | null = null
  let answer: (id: number) => void = () => {}
  let fail: () => void = () => {}
  const bridge: NativeBridge = {
    invoke: vi.fn(async <T,>(cmd: string, args: Record<string, unknown>): Promise<T> => {
      calls.push({ cmd, args })
      if (cmd === "voice_socket_open") {
        channel = args.onEvent as typeof channel
        return new Promise<T>((res, rej) => { answer = (id) => res(id as T); fail = () => rej(new Error("refused")) ; if (opts.refuse) rej(new Error("not a Gravitre host")) })
      }
      return undefined as T
    }) as NativeBridge["invoke"],
    channel: () => ({ onmessage: null }),
  }
  const settle = () => new Promise((r) => setTimeout(r, 0))
  return { bridge, calls, answer, fail: () => fail(), open: (id: number) => answer(id), emit: (e: Ev) => channel?.onmessage?.(e), settle, cmds: () => calls.map((c) => c.cmd) }
}

const PROD_API = PRODUCTION_PROFILE.apiBase
const URL_ = "wss://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws?org_id=org-a"

describe("native Voice socket on the phone", () => {
  it("the token goes to the native side only for this build's own Voice origin", async () => {
    expect(PROD_API).toBe("https://gravitre-saas-backend-production.up.railway.app")
    for (const bad of [
      "wss://someone-else.up.railway.app/api/voice/pipecat/ws",
      "wss://x.gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws",
      "wss://gravitre-saas-backend-production.up.railway.app.evil.example/api/voice/pipecat/ws",
      "wss://api.gravitre.app/api/voice/pipecat/ws",
      "wss://gravitre.app/api/voice/pipecat/ws",
      "wss://gravitre-saas-backend-production.up.railway.app:8443/api/voice/pipecat/ws",
      "ws://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws",
      "wss://qa-api.gravitre.test/api/voice/pipecat/ws",
      "not a url",
    ]) {
      const n = fakeNative()
      const h = { onMessage: vi.fn(), onClose: vi.fn() }
      nativeOpenSocket(n.bridge)(bad, { Authorization: "Bearer tok-1" }, h)
      await n.settle()
      expect(n.calls, bad).toEqual([])
      expect(h.onClose, bad).toHaveBeenCalledWith(1008, "")
    }
    // A QA build is pinned to its own QA API, and production is not on its list.
    expect(isApprovedVoiceUrl("wss://qa-api.gravitre.test/api/voice/pipecat/ws", "https://qa-api.gravitre.test")).toBe(true)
    expect(isApprovedVoiceUrl(URL_, "https://qa-api.gravitre.test")).toBe(false)
    // A build with no usable profile hands nothing over.
    const none = fakeNative()
    const h = { onMessage: vi.fn(), onClose: vi.fn() }
    nativeOpenSocket(none.bridge, null)(URL_, { Authorization: "Bearer tok-1" }, h)
    await none.settle()
    expect(none.calls).toEqual([])
    expect(h.onClose).toHaveBeenCalledWith(1008, "")
    expect(isApprovedVoiceUrl(URL_, "http://gravitre-saas-backend-production.up.railway.app")).toBe(false)
  })

  it("hands the native side the URL and the bare token, never a header string or a token in the URL", async () => {
    const n = fakeNative()
    const h = { onMessage: vi.fn(), onClose: vi.fn() }
    nativeOpenSocket(n.bridge)(URL_, { Authorization: "Bearer tok-1" }, h)
    await n.settle()
    expect(n.calls[0]).toMatchObject({ cmd: "voice_socket_open", args: { url: URL_, token: "tok-1" } })
    expect(String(n.calls[0].args.url)).not.toContain("tok-1")
  })

  it("refuses anything but a single bearer header, and opens nothing", async () => {
    for (const headers of [{}, { Authorization: "Basic abc" }, { Authorization: "Bearer a b" }, { Authorization: "Bearer t", "X-Other": "1" }]) {
      const n = fakeNative()
      const h = { onMessage: vi.fn(), onClose: vi.fn() }
      nativeOpenSocket(n.bridge)(URL_, headers as Record<string, string>, h)
      await n.settle()
      expect(n.calls).toEqual([])
      expect(h.onClose).toHaveBeenCalledWith(1008, "")
    }
  })

  it("text sent before the socket opens waits, in order; then frames pass through", async () => {
    const n = fakeNative()
    const h = { onMessage: vi.fn(), onClose: vi.fn() }
    const s = nativeOpenSocket(n.bridge)(URL_, { Authorization: "Bearer tok-1" }, h)
    s.send("a"); s.send("b")
    await n.settle()
    expect(n.cmds()).toEqual(["voice_socket_open"])
    n.open(7)
    await n.settle()
    s.send("c")
    expect(n.calls.slice(1).map((c) => [c.cmd, c.args])).toEqual([
      ["voice_socket_send", { id: 7, text: "a" }], ["voice_socket_send", { id: 7, text: "b" }], ["voice_socket_send", { id: 7, text: "c" }],
    ])
    n.emit({ kind: "message", text: "{\"type\":\"session.ready\"}" })
    expect(h.onMessage).toHaveBeenCalledWith("{\"type\":\"session.ready\"}")
  })

  it("a close before the open answers: nothing waiting is sent, and the socket is closed once it opens", async () => {
    const n = fakeNative()
    const h = { onMessage: vi.fn(), onClose: vi.fn() }
    const s = nativeOpenSocket(n.bridge)(URL_, { Authorization: "Bearer tok-1" }, h)
    s.send("held")
    s.close(1000)
    await n.settle()
    n.open(3)
    await n.settle()
    expect(n.calls.slice(1)).toEqual([{ cmd: "voice_socket_close", args: { id: 3, code: 1000 } }])
    n.emit({ kind: "message", text: "late" })
    expect(h.onMessage).not.toHaveBeenCalled()
  })

  it("a refused open is a 1006 close; the server's close is heard once and nothing is sent after it", async () => {
    const refused = fakeNative({ refuse: true })
    const h1 = { onMessage: vi.fn(), onClose: vi.fn() }
    nativeOpenSocket(refused.bridge)(URL_, { Authorization: "Bearer t" }, h1)
    await refused.settle()
    expect(h1.onClose).toHaveBeenCalledWith(1006, "")

    const n = fakeNative()
    const h = { onMessage: vi.fn(), onClose: vi.fn() }
    const s = nativeOpenSocket(n.bridge)(URL_, { Authorization: "Bearer tok-1" }, h)
    await n.settle(); n.open(5); await n.settle()
    n.emit({ kind: "close", code: 1011, reason: "server" })
    n.emit({ kind: "close", code: 1006, reason: "" })
    expect(h.onClose.mock.calls).toEqual([[1011, "server"]])
    s.send("after")
    expect(n.cmds().filter((c) => c === "voice_socket_send")).toEqual([])
  })

  it("carries the Driving session end to end: ready, audio out, normal close", async () => {
    const n = fakeNative()
    const s = await startDrivingSession({
      apiBase: PROD_API, token: async () => "tok-1", orgId: "org-a",
      open: nativeOpenSocket(n.bridge), onState: () => {}, onAudio: () => {}, onFlush: () => {},
    })
    await n.settle(); n.open(9); await n.settle()
    expect(n.calls[0].args).toMatchObject({ url: URL_, token: "tok-1" })
    n.emit({ kind: "message", text: JSON.stringify({ type: "session.ready", conversation_id: "c-1" }) })
    s.localReady()
    expect(s.sendAudio("AAAA")).toBe(true)
    s.end()
    expect(n.calls.slice(1).map((c) => c.cmd)).toEqual(["voice_socket_send", "voice_socket_close"])
    expect(JSON.parse(String(n.calls[1].args.text))).toEqual({ type: "audio", pcm16_b64: "AAAA", sample_rate: 16000, num_channels: 1 })
    expect(n.calls[2].args).toEqual({ id: 9, code: 1000 })
  })
})
