import { describe, expect, it, vi } from "vitest"
import { startDrivingSession, drivingUrl, type DrivingSocket, type SocketHandlers } from "../lib/driving-session"

/** A fake socket: records what the client sends and lets the test play the server. */
function fakeTransport() {
  const sockets: { url: string; headers: Record<string, string>; sent: unknown[]; closed: { code: number } | null; h: SocketHandlers }[] = []
  const open = vi.fn((url: string, headers: Record<string, string>, h: SocketHandlers): DrivingSocket => {
    const s = { url, headers, sent: [] as unknown[], closed: null as { code: number } | null, h }
    sockets.push(s)
    return { send: (text) => s.sent.push(JSON.parse(text)), close: (code) => { s.closed = { code } } }
  })
  const server = (i: number) => ({
    send: (frame: unknown) => sockets[i].h.onMessage(JSON.stringify(frame)),
    raw: (text: string) => sockets[i].h.onMessage(text),
    close: (code: number, reason = "") => sockets[i].h.onClose(code, reason),
  })
  return { open, sockets, server }
}
const rtvi = (type: string, data?: unknown) => ({ label: "rtvi-ai", type, ...(data ? { data } : {}) })
const BASE = { apiBase: "https://api.gravitre.test", token: async () => "tok-1", orgId: "org-a" }

async function started(extra: Record<string, unknown> = {}) {
  const t = fakeTransport()
  const onState = vi.fn()
  const onAudio = vi.fn()
  const onFlush = vi.fn()
  const s = await startDrivingSession({ ...BASE, open: t.open, onState, onAudio, onFlush, ...extra })
  return { t, s, onState, onAudio, onFlush, last: () => onState.mock.calls.at(-1)![0] }
}

describe("Driving session (Voice contract ff730e314), behind the gate", () => {
  it("opens the contracted socket with the bearer token in a header, never in the URL", async () => {
    const { t } = await started({ conversationId: "c-9" })
    expect(t.sockets).toHaveLength(1)
    const u = new URL(t.sockets[0].url)
    expect(u.protocol).toBe("wss:")
    expect(u.pathname).toBe("/api/voice/pipecat/ws")
    expect(u.searchParams.get("org_id")).toBe("org-a")
    expect(u.searchParams.get("conversation_id")).toBe("c-9")
    expect(u.search).not.toContain("tok-1")
    expect(u.searchParams.has("access_token")).toBe(false)
    expect(t.sockets[0].headers).toEqual({ Authorization: "Bearer tok-1" })
    expect(drivingUrl("http://localhost:8000", "org-a", null)).toBe("ws://localhost:8000/api/voice/pipecat/ws?org_id=org-a")
  })

  it("no token: opens nothing and ends as refused", async () => {
    const { t, last } = await started({ token: async () => null })
    expect(t.open).not.toHaveBeenCalled()
    expect(last()).toMatchObject({ state: "ended", endedBy: "refused" })
  })

  it("sends audio only after session.ready and the phone is ready; only audio frames, in the contracted shape", async () => {
    const { t, s, last } = await started()
    expect(s.sendAudio("AAAA")).toBe(false)
    t.server(0).send({ type: "session.ready", org_id: "org-a", conversation_id: "c-1", media_transport: "websocket_pcm16_json" })
    expect(s.sendAudio("AAAA")).toBe(false)
    s.localReady()
    expect(last().state).toBe("listening")
    expect(s.sendAudio("AAAA")).toBe(true)
    expect(t.sockets[0].sent).toEqual([{ type: "audio", pcm16_b64: "AAAA", sample_rate: 16000, num_channels: 1 }])
    // Capture stays on while answering, for barge-in.
    t.server(0).send(rtvi("bot-started-speaking"))
    expect(s.sendAudio("BBBB")).toBe(true)
  })

  it("plays reply audio and drops what arrives for a cut reply", async () => {
    const { t, s, onAudio, onFlush } = await started()
    t.server(0).send({ type: "session.ready", conversation_id: "c-1" })
    s.localReady()
    t.server(0).send({ type: "audio", pcm16_b64: "R1a", sample_rate: 24000, num_channels: 1, reply_id: 1 })
    expect(onAudio).toHaveBeenLastCalledWith({ pcm16b64: "R1a", sampleRate: 24000, channels: 1, replyId: 1 })
    t.server(0).send({ type: "speech.interrupted", interrupted: true, reply_id: 1 })
    expect(onFlush).toHaveBeenCalledTimes(1)
    t.server(0).send({ type: "audio", pcm16_b64: "R1b", sample_rate: 24000, num_channels: 1, reply_id: 1 })
    expect(onAudio).toHaveBeenCalledTimes(1)
    // The next reply plays.
    t.server(0).send({ type: "audio", pcm16_b64: "R2", sample_rate: 24000, num_channels: 1, reply_id: 2 })
    expect(onAudio).toHaveBeenCalledTimes(2)
  })

  it("an interruption without a reply id cuts every reply heard so far", async () => {
    const { t, s, onAudio } = await started()
    t.server(0).send({ type: "session.ready", conversation_id: "c-1" })
    s.localReady()
    t.server(0).send({ type: "audio", pcm16_b64: "x", sample_rate: 24000, num_channels: 1, reply_id: 3 })
    t.server(0).send({ type: "speech.interrupted", interrupted: true })
    t.server(0).send({ type: "audio", pcm16_b64: "y", sample_rate: 24000, num_channels: 1, reply_id: 3 })
    expect(onAudio).toHaveBeenCalledTimes(1)
  })

  it("a native pause stops sending and playing; resume listens again", async () => {
    const { t, s, onAudio, onFlush, last } = await started()
    t.server(0).send({ type: "session.ready", conversation_id: "c-1" })
    s.localReady()
    s.nativePause("call")
    expect(last()).toMatchObject({ state: "paused", pauseReason: "call" })
    expect(onFlush).toHaveBeenCalled()
    expect(s.sendAudio("AAAA")).toBe(false)
    t.server(0).send({ type: "audio", pcm16_b64: "late", sample_rate: 24000, num_channels: 1, reply_id: 4 })
    expect(onAudio).not.toHaveBeenCalled()
    s.nativeResume()
    expect(last().state).toBe("listening")
  })

  it("end closes normally (1000) and nothing from that socket counts afterwards", async () => {
    const { t, s, onAudio, last } = await started()
    t.server(0).send({ type: "session.ready", conversation_id: "c-1" })
    s.localReady()
    s.end()
    expect(t.sockets[0].closed).toEqual({ code: 1000 })
    expect(last()).toMatchObject({ state: "ended", endedBy: "user" })
    t.server(0).send(rtvi("bot-started-speaking"))
    t.server(0).send({ type: "audio", pcm16_b64: "late", sample_rate: 24000, num_channels: 1, reply_id: 1 })
    t.server(0).close(1006)
    expect(last()).toMatchObject({ state: "ended", endedBy: "user" })
    expect(onAudio).not.toHaveBeenCalled()
    expect(s.sendAudio("AAAA")).toBe(false)
  })

  it("an admission error ends the session as refused; a close ends it as closed", async () => {
    const a = await started()
    a.t.server(0).send({ type: "error", error: "Seat required", error_class: "forbidden" })
    expect(a.last()).toMatchObject({ state: "ended", endedBy: "refused" })
    const b = await started()
    b.t.server(0).send({ type: "session.ready", conversation_id: "c-1" })
    b.t.server(0).close(1011, "server error")
    expect(b.last()).toMatchObject({ state: "ended", endedBy: "closed", closeCode: 1011 })
  })

  it("a refused turn is flagged as not finished, never retried or resent", async () => {
    const { t, s, last } = await started()
    t.server(0).send({ type: "session.ready", conversation_id: "c-1" })
    s.localReady()
    s.sendAudio("TURN")
    t.server(0).send(rtvi("bot-llm-started"))
    t.server(0).send(rtvi("bot-llm-stopped"))
    t.server(0).send(rtvi("error", { error: "I couldn't finish that just now. Try it again in a moment.", fatal: false }))
    expect(last()).toMatchObject({ state: "listening", lastTurnFailed: true })
    // Only the one audio frame the phone sent; nothing replayed.
    expect(t.sockets[0].sent).toHaveLength(1)
  })

  it("reconnect resumes the KNOWN conversation on a new socket and drops the old one's frames", async () => {
    const { t, s, onAudio, last } = await started()
    t.server(0).send({ type: "session.ready", conversation_id: "c-7" })
    s.localReady()
    s.nativePause("audio")
    await s.reconnect()
    expect(t.sockets[0].closed).toEqual({ code: 1000 })
    expect(new URL(t.sockets[1].url).searchParams.get("conversation_id")).toBe("c-7")
    expect(last().state).toBe("connecting")
    t.server(0).send({ type: "audio", pcm16_b64: "old", sample_rate: 24000, num_channels: 1, reply_id: 1 })
    t.server(0).send(rtvi("bot-started-speaking"))
    expect(onAudio).not.toHaveBeenCalled()
    expect(last().state).toBe("connecting")
    t.server(1).send({ type: "session.ready", conversation_id: "c-7" })
    s.localReady()
    expect(last().state).toBe("listening")
    // With the new socket live, the old one's late audio, ready and close still count for nothing.
    t.server(0).send({ type: "audio", pcm16_b64: "old", sample_rate: 24000, num_channels: 1, reply_id: 9 })
    t.server(0).send({ type: "session.ready", conversation_id: "c-other" })
    t.server(0).close(1006)
    expect(onAudio).not.toHaveBeenCalled()
    expect(last().state).toBe("listening")
    t.server(1).close(1006)
    await s.reconnect()
    expect(new URL(t.sockets[2].url).searchParams.get("conversation_id")).toBe("c-7")
  })

  it("never resumes a conversation it didn't know: no id before ready means a new one", async () => {
    const { t, s } = await started()
    // The socket dropped before ready: reconnect must not invent a conversation id.
    t.server(0).close(1006)
    await s.reconnect()
    expect(t.sockets).toHaveLength(1)
  })

  it("after the socket drops, reconnect recovers the known conversation; after End or a refusal it doesn't", async () => {
    const a = await started()
    a.t.server(0).send({ type: "session.ready", conversation_id: "c-5" })
    a.t.server(0).close(1006)
    expect(await a.s.reconnect()).toBe(true)
    expect(new URL(a.t.sockets[1].url).searchParams.get("conversation_id")).toBe("c-5")
    expect(a.last().state).toBe("connecting")
    const b = await started()
    b.t.server(0).send({ type: "session.ready", conversation_id: "c-6" })
    b.s.end()
    expect(await b.s.reconnect()).toBe(false)
    const c = await started({ conversationId: "c-8" })
    c.t.server(0).send({ type: "error", error: "no", error_class: "forbidden" })
    expect(await c.s.reconnect()).toBe(false)
    expect(c.t.sockets).toHaveLength(1)
  })

  it("ignores frames that aren't JSON or aren't in the contract", async () => {
    const { t, s, last } = await started()
    t.server(0).send({ type: "session.ready", conversation_id: "c-1" })
    s.localReady()
    t.server(0).raw("not json")
    t.server(0).send({ type: "bot-transcription", text: "SECRET answer text" })
    t.server(0).send({ type: "assistant_turn.complete", text: "SECRET" })
    expect(last().state).toBe("listening")
    expect(JSON.stringify(last())).not.toContain("SECRET")
  })
})
