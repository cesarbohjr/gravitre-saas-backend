import { describe, expect, it } from "vitest"
import { DRIVING_START, drive, frameToEvent, screenState, type DrivingEvent, type DrivingMachine } from "../lib/driving-state"

const rtvi = (type: string, data?: unknown) => ({ label: "rtvi-ai", type, ...(data ? { data } : {}) })
const run = (events: DrivingEvent[], from: DrivingMachine = DRIVING_START) => events.reduce(drive, from)
const ev = (frame: unknown, gen = 1) => frameToEvent(frame, gen)!

const READY: DrivingEvent[] = [ev({ type: "session.ready", org_id: "org-a", conversation_id: "c-1" }), { kind: "local-ready", gen: 1 }]

describe("frames from the socket (FRONT_007_DRIVING_VOICE_CONTRACT)", () => {
  it("reads only the contracted markers; anything else is ignored", () => {
    expect(frameToEvent(rtvi("bot-llm-started"), 1)).toEqual({ kind: "marker", marker: "bot-llm-started", gen: 1 })
    expect(frameToEvent({ type: "session.ready", conversation_id: "c-9" }, 2)).toEqual({ kind: "ready", conversationId: "c-9", gen: 2 })
    expect(frameToEvent({ type: "speech.interrupted", interrupted: true, reply_id: 3 }, 1)).toEqual({ kind: "interrupted", gen: 1 })
    expect(frameToEvent(rtvi("error", { error: "I couldn't finish that just now.", fatal: false }), 1)).toEqual({ kind: "turn-error", fatal: false, gen: 1 })
    expect(frameToEvent({ type: "error", error: "no", error_class: "forbidden" }, 1)).toEqual({ kind: "refused", errorClass: "forbidden", gen: 1 })
    // Wrong label, unknown type, audio and capability fields are not state.
    expect(frameToEvent({ label: "other", type: "bot-llm-started" }, 1)).toBeNull()
    expect(frameToEvent(rtvi("bot-transcription"), 1)).toBeNull()
    expect(frameToEvent({ type: "audio", pcm16_b64: "AA==", reply_id: 1 }, 1)).toBeNull()
    expect(frameToEvent("not json", 1)).toBeNull()
  })
})

describe("phone state mapping", () => {
  it("listens only after session.ready and the phone's mic and audio route are ready", () => {
    expect(run([READY[0]]).state).toBe("connecting")
    expect(run([READY[1]]).state).toBe("connecting")
    const m = run(READY)
    expect(m.state).toBe("listening")
    // A ready frame alone doesn't mean the conversation is saved.
    expect(m.saved).toBe(false)
  })

  it("follows a full turn: listening → thinking → speaking → listening after playout drains", () => {
    let m = run([...READY, ev(rtvi("user-started-speaking")), ev(rtvi("user-stopped-speaking"))])
    expect(m.state).toBe("listening")
    m = drive(m, ev(rtvi("bot-llm-started")))
    expect(m.state).toBe("thinking")
    m = run([ev(rtvi("bot-started-speaking")), { kind: "playout", active: true, gen: 1 }], m)
    expect(m.state).toBe("speaking")
    m = run([ev(rtvi("bot-llm-stopped")), ev(rtvi("bot-stopped-speaking"))], m)
    // Queued audio can outlast the server's marker: still speaking until local playout drains.
    expect(m.state).toBe("speaking")
    m = drive(m, { kind: "playout", active: false, gen: 1 })
    expect(m.state).toBe("listening")
    expect(m.lastTurnFailed).toBe(false)
  })

  it("a nonfatal turn error ends the pending answer and is never read as delivered", () => {
    const m = run([...READY, ev(rtvi("bot-llm-started")), ev(rtvi("bot-llm-stopped")), ev(rtvi("error", { error: "x", fatal: false }))])
    expect(m.state).toBe("listening")
    expect(m.lastTurnFailed).toBe(true)
    // The next turn clears it.
    expect(run([ev(rtvi("bot-llm-started"))], m).lastTurnFailed).toBe(false)
  })

  it("a fatal error or an admission refusal ends the session", () => {
    expect(run([...READY, ev(rtvi("error", { error: "x", fatal: true }))]).state).toBe("ended")
    const refused = run([ev({ type: "error", error: "no", error_class: "not_enabled" })])
    expect(refused.state).toBe("ended")
    expect(refused.endedBy).toBe("refused")
  })

  it("barge-in flushes the reply and goes back to listening", () => {
    const m = run([...READY, ev(rtvi("bot-llm-started")), ev(rtvi("bot-started-speaking")), { kind: "playout", active: true, gen: 1 }, ev({ type: "speech.interrupted", interrupted: true }), ev(rtvi("user-started-speaking"))])
    expect(m.state).toBe("listening")
  })

  it("a native interruption pauses; late speech or model markers don't override it", () => {
    let m = run([...READY, ev(rtvi("bot-started-speaking")), { kind: "native-pause", reason: "call", gen: 1 }])
    expect(m.state).toBe("paused")
    expect(m.pauseReason).toBe("call")
    m = run([ev(rtvi("bot-llm-started")), ev(rtvi("bot-started-speaking")), { kind: "playout", active: true, gen: 1 }, ev(rtvi("user-started-speaking"))], m)
    expect(m.state).toBe("paused")
    // Resumes only when the phone says the route and mic are usable again.
    m = drive(m, { kind: "native-resume", gen: 1 })
    expect(m.state).toBe("listening")
    expect(m.pauseReason).toBeNull()
  })

  it("ended is final: the user ending, or the socket closing", () => {
    const byUser = run([...READY, { kind: "user-end", gen: 1 }])
    expect(byUser.state).toBe("ended")
    expect(byUser.endedBy).toBe("user")
    const closed = run([...READY, { kind: "closed", code: 1011, reason: "server error", gen: 1 }])
    expect(closed.state).toBe("ended")
    expect(closed.endedBy).toBe("closed")
    expect(closed.closeCode).toBe(1011)
    for (const late of [ev(rtvi("bot-started-speaking")), { kind: "native-resume", gen: 1 } as DrivingEvent, { kind: "local-ready", gen: 1 } as DrivingEvent]) {
      expect(drive(closed, late).state).toBe("ended")
    }
    // Not even a reconnect restarts an ended session: a new session starts from the beginning, on purpose.
    expect(drive(byUser, { kind: "reconnect", gen: 2 }).state).toBe("ended")
    expect(drive(closed, { kind: "user-end", gen: 1 }).endedBy).toBe("closed")
  })

  it("contract replay: ordered markers, then an old-generation playback callback after close, leaves it ended", () => {
    const markers = ["user-started-speaking", "user-stopped-speaking", "bot-llm-started", "bot-started-speaking", "bot-llm-stopped", "bot-stopped-speaking"]
    let m = run([...READY, ...markers.map((t) => ev(rtvi(t))), { kind: "playout", active: false, gen: 1 }])
    expect(m.state).toBe("listening")
    m = drive(m, { kind: "closed", code: 1000, reason: "", gen: 1 })
    m = drive(m, { kind: "playout", active: true, gen: 0 })
    expect(m.state).toBe("ended")
  })

  it("a reconnect starts a new generation; the old socket's callbacks are dropped", () => {
    let m = run([...READY, { kind: "native-pause", reason: "audio", gen: 1 }])
    m = drive(m, { kind: "reconnect", gen: 2 })
    expect(m.gen).toBe(2)
    expect(m.state).toBe("connecting")
    // Late frames from generation 1 change nothing.
    m = run([ev(rtvi("bot-started-speaking"), 1), { kind: "playout", active: true, gen: 1 }, ev({ type: "session.ready", conversation_id: "c-1" }, 1)], m)
    expect(m.state).toBe("connecting")
    m = run([ev({ type: "session.ready", conversation_id: "c-1" }, 2), { kind: "local-ready", gen: 2 }], m)
    expect(m.state).toBe("listening")
  })

  it("screen states: the Driving layout shows thinking and speaking as Answering; nothing before ready", () => {
    expect(screenState(run(READY))).toBe("listening")
    expect(screenState(run([...READY, ev(rtvi("bot-llm-started"))]))).toBe("answering")
    expect(screenState(run([...READY, ev(rtvi("bot-started-speaking"))]))).toBe("answering")
    expect(screenState(run([...READY, { kind: "native-pause", reason: "call", gen: 1 }]))).toBe("paused")
    expect(screenState(DRIVING_START)).toBeNull()
    expect(screenState(run([...READY, { kind: "user-end", gen: 1 }]))).toBeNull()
  })
})
