import { appendFile } from "node:fs/promises"
import { test, expect, type APIRequestContext, type Page } from "@playwright/test"

// V2 turn-arbitration controls in the browser tier (provider-free).
// The harness replays Deepgram Flux turn frames on the clock of the mic PCM it
// actually receives from this browser; STT stays scripted. Each control must
// end with one committed turn, no speech before that commitment, nothing
// unheard credited, and no external egress. Not a physical or live result.

const WS_BASE = process.env.PIPECAT_HARNESS_URL ?? "http://127.0.0.1:8799"
const OUT = process.env.VOICE_TURN_CONTROL_OUT

const FULL_PAUSE = "which account is our priority this quarter"
const FRAGMENT = "which account is our"
const REPLY = "Acme is the priority account this quarter. Northwind comes next."
const CLARIFY = "Sure, what would you like me to check?"
const CORRECTION_FULL = "show me last week no last month"
const CORRECTION_REPLY = "Here is last month."
const OVERLAP_UTTERANCE = "wait which one is second"
const OVERLAP_SECOND_REPLY = "Northwind is second."
const USER_UTTERANCE = "which account is our priority this quarter"
const LONG_REPLY = "Acme is the priority account this quarter because its renewal is due and its usage doubled, " +
  "and the team has three open expansion threads with them that need attention before the board review."
const BACKCHANNEL = "mm-hmm"
const DROP_REPLY_SENTENCES = [
  "Acme is the priority account now.",
  "Its renewal is due in six weeks.",
  "Its usage doubled since the spring.",
  "The team has three expansion threads.",
  "Northwind comes next on the list.",
  "Its pilot ends in two weeks.",
  "Globex is third this quarter.",
  "Its contract is stable for now.",
  "Its champion just changed roles recently.",
  "It needs a new executive sponsor.",
]
const DROP_REPLY = DROP_REPLY_SENTENCES.join(" ")
const RESUME_UTTERANCE = "what did you just say"
const RESUME_REPLY = "I said Acme is the priority account."
const TRUNCATION_MARKER = "[interrupted: the user did not hear the rest of this reply]"

type SttEvent = { event: string; t_ms: number; audio_ms: number | null; text: string }
type TtsEvent = { t_ms: number; text: string }
type HarnessState = {
  stt_events: SttEvent[]
  tts_events: TtsEvent[]
  llm_query_events: { t_ms: number; query: string; history?: string[] }[]
  disconnect_reconcile?: (Record<string, unknown> | null)[]
  seeded_conversation_id: string
  conversation_messages: { conversation_id: string; role: string; content: string }[]
  external_egress?: string[]
}

async function state(request: APIRequestContext): Promise<HarnessState> {
  return (await request.get(`${WS_BASE}/harness/state`)).json()
}

async function arm(request: APIRequestContext, script: Record<string, unknown>) {
  const res = await request.post(`${WS_BASE}/harness/turn-script`, { data: script })
  expect(res.status(), await res.text()).toBe(200)
}

async function openSession(page: Page) {
  await page.goto(`/e2e/voice-duplex?transport=pipecat&ws=${encodeURIComponent(WS_BASE)}`)
  const harness = page.getByTestId("voice-duplex-harness")
  await expect.poll(async () => harness.getAttribute("data-ready"), { timeout: 10_000 }).toBe("true")
  await page.getByTestId("voice-duplex-start").click()
  await expect.poll(async () => harness.getAttribute("data-session-ready"), { timeout: 20_000 }).toBe("true")
  await expect.poll(async () => Number(await harness.getAttribute("data-pcm-bytes")), { timeout: 15_000 }).toBeGreaterThan(0)
  return harness
}

// Each socket resumes a conversation the harness seeded with one prior exchange.
const SEEDED = new Set(["Remember that Acme is the priority account.", "Noted, Acme is the priority."])

function rows(s: HarnessState, role: string) {
  return s.conversation_messages
    .filter((r) => r.conversation_id === s.seeded_conversation_id && r.role === role && !SEEDED.has(r.content))
    .map((r) => r.content)
}

async function record(name: string, s: HarnessState, extra: Record<string, unknown>) {
  if (!OUT) return
  const finals = s.stt_events.filter((e) => e.event === "final")
  const summary = {
    control: name,
    stt: s.stt_events.map((e) => ({ event: e.event, audio_ms: e.audio_ms, chars: e.text.length })),
    first_tts_after_final_ms: finals.length && s.tts_events.length ? Math.round(s.tts_events[0].t_ms - finals[0].t_ms) : null,
    tts_lines: s.tts_events.length,
    model_runs: s.llm_query_events.length,
    ...extra,
  }
  await appendFile(OUT, JSON.stringify(summary) + "\n")
}

test.describe("V2 browser turn controls", () => {
  test.use({ bypassCSP: true })
  // The render-smoke harness takes text turns only and refuses turn scripts.
  test.skip(process.env.VOICE_SCRIPTED_RENDER_SMOKE === "1", "Scripted turn controls run on the default harness")

  for (const pause of [400, 800, 1200]) {
    test(`thinking pause ${pause} ms: one committed turn, no speech in the pause`, async ({ page, context, request }) => {
      await context.grantPermissions(["microphone"])
      await arm(request, { mode: "pause", pause_ms: pause })
      const harness = await openSession(page)
      await expect.poll(async () => harness.getAttribute("data-assistant-text"), { timeout: 30_000 }).toBe(REPLY)
      await expect(harness).toHaveAttribute("data-user-text", FULL_PAUSE)

      const s = await state(request)
      const finals = s.stt_events.filter((e) => e.event === "final")
      expect(finals.map((e) => e.text)).toEqual([FULL_PAUSE])
      const eager = s.stt_events.filter((e) => e.event === "eager")
      expect(eager.length).toBe(pause > 200 ? 1 : 0)
      // Nothing was synthesized before the authoritative final.
      expect(s.tts_events.filter((t) => t.t_ms < finals[0].t_ms)).toEqual([])
      // A speculative run on the fragment may be prepared but is never heard.
      expect(s.tts_events.some((t) => t.text.includes(CLARIFY))).toBe(false)
      expect(rows(s, "user")).toEqual([FULL_PAUSE])
      expect(rows(s, "assistant")).toEqual([REPLY])
      expect(Number(await harness.getAttribute("data-stale-audio-frames"))).toBe(0)
      expect(s.external_egress ?? []).toEqual([])
      await record(`pause_${pause}`, s, {
        fragment_model_runs: s.llm_query_events.filter((q) => q.query === FRAGMENT).length,
      })
    })
  }

  test("mid-sentence correction: the corrected request is the one committed turn", async ({ page, context, request }) => {
    await context.grantPermissions(["microphone"])
    await arm(request, { mode: "correction" })
    const harness = await openSession(page)
    await expect.poll(async () => harness.getAttribute("data-assistant-text"), { timeout: 30_000 }).toBe(CORRECTION_REPLY)
    await expect(harness).toHaveAttribute("data-user-text", CORRECTION_FULL)

    const s = await state(request)
    const finals = s.stt_events.filter((e) => e.event === "final")
    expect(finals.map((e) => e.text)).toEqual([CORRECTION_FULL])
    expect(s.tts_events.filter((t) => t.t_ms < finals[0].t_ms)).toEqual([])
    expect(s.tts_events.some((t) => t.text.includes(CLARIFY))).toBe(false)
    expect(rows(s, "user")).toEqual([CORRECTION_FULL])
    expect(rows(s, "assistant")).toEqual([CORRECTION_REPLY])
    expect(Number(await harness.getAttribute("data-stale-audio-frames"))).toBe(0)
    expect(s.external_egress ?? []).toEqual([])
    await record("correction", s, {})
  })

  test("overlap: speech over the reply cuts it and becomes the next turn", async ({ page, context, request }) => {
    await context.grantPermissions(["microphone"])
    await arm(request, { mode: "overlap" })
    const harness = await openSession(page)
    await expect.poll(async () => harness.getAttribute("data-assistant-text"), { timeout: 30_000 }).toBe(OVERLAP_SECOND_REPLY)
    await expect(harness).toHaveAttribute("data-user-text", OVERLAP_UTTERANCE)

    const s = await state(request)
    const starts = s.stt_events.filter((e) => e.event === "start")
    expect(starts).toHaveLength(2)
    // The first reply was being synthesized before the user spoke over it.
    expect(s.tts_events[0].t_ms).toBeLessThan(starts[1].t_ms)
    expect(s.tts_events.some((t) => t.text.includes(OVERLAP_SECOND_REPLY))).toBe(true)
    // The browser was told the first reply was cut, and no audio of it played after.
    expect(Number(await harness.getAttribute("data-interrupted-reply"))).toBeGreaterThanOrEqual(0)
    expect(Number(await harness.getAttribute("data-stale-audio-frames"))).toBe(0)
    expect(rows(s, "user")).toEqual(["which account is our priority this quarter", OVERLAP_UTTERANCE])
    const assistant = rows(s, "assistant")
    expect(assistant.at(-1)).toBe(OVERLAP_SECOND_REPLY)
    expect(s.external_egress ?? []).toEqual([])
    await record("overlap", s, { assistant_rows: assistant.length })
  })

  test("backchannel: mm-hmm over the reply neither cuts it nor becomes a turn", async ({ page, context, request }) => {
    await context.grantPermissions(["microphone"])
    await arm(request, { mode: "backchannel" })
    const harness = await openSession(page)
    await expect.poll(async () => (await state(request)).stt_events.filter((e) => e.event === "final").length,
      { timeout: 30_000 }).toBe(2)
    await expect.poll(async () => harness.getAttribute("data-assistant-text"), { timeout: 30_000 }).toBe(LONG_REPLY)
    // Leave time for any wrong second turn to start before asserting there is none.
    await page.waitForTimeout(1500)
    const s = await state(request)
    const starts = s.stt_events.filter((e) => e.event === "start")
    expect(starts).toHaveLength(2)
    expect(s.tts_events[0].t_ms).toBeLessThan(starts[1].t_ms)
    expect(Number(await harness.getAttribute("data-interrupted-reply"))).toBe(-1)
    expect(Number(await harness.getAttribute("data-stale-audio-frames"))).toBe(0)
    expect(s.llm_query_events.map((e) => e.query)).toEqual([USER_UTTERANCE])
    expect(rows(s, "user")).toEqual([USER_UTTERANCE])
    expect(rows(s, "assistant")).toEqual([LONG_REPLY])
    expect(s.external_egress ?? []).toEqual([])
    await record("backchannel", s, {})
  })

  // The harness emits frames after the Flux adapter, so this exercises the
  // downstream defence against an exact provider retransmission, not the
  // adapter's own turn-index fence (that one is pinned by a unit control).
  test("duplicate final: an exact retransmitted final is one committed turn", async ({ page, context, request }) => {
    await context.grantPermissions(["microphone"])
    await arm(request, { mode: "duplicate_final" })
    const harness = await openSession(page)
    await expect.poll(async () => harness.getAttribute("data-assistant-text"), { timeout: 30_000 }).toBe(REPLY)
    await page.waitForTimeout(1500)
    const s = await state(request)
    expect(s.stt_events.filter((e) => e.event === "final_replay")).toHaveLength(1)
    expect(s.llm_query_events.map((e) => e.query)).toEqual([USER_UTTERANCE])
    expect(s.tts_events.map((t) => t.text.trim()).join(" ")).toBe(REPLY)
    expect(rows(s, "user")).toEqual([USER_UTTERANCE])
    expect(rows(s, "assistant")).toEqual([REPLY])
    expect(Number(await harness.getAttribute("data-stale-audio-frames"))).toBe(0)
    expect(s.external_egress ?? []).toEqual([])
    await record("duplicate_final", s, {})
  })

  // V2/V4 reconnect: the socket drops while a long reply is still playing, then
  // the browser opens a new socket on the same conversation. Only what the
  // browser reported as played may be stored or reach the next turn's model.
  test("reconnect after a mid-reply drop: only the heard prefix is stored and recalled", async ({ page, context, request }) => {
    await context.grantPermissions(["microphone"])
    await arm(request, { mode: "drop" })
    const harness = await openSession(page)
    await expect.poll(async () => (await state(request)).tts_events.length, { timeout: 30_000 }).toBeGreaterThan(0)
    // About 2.4 s of reply audio in ten short sentences; drop after ~1.2 s so
    // periodic playback reports (every 500 ms) exist and most was never played.
    // The harness TTS has no word timings, so heard text ends on a sentence.
    await page.waitForTimeout(1200)
    await page.getByTestId("voice-duplex-start").click()
    await expect(harness).toHaveAttribute("data-active", "false")

    await expect.poll(async () => (await state(request)).disconnect_reconcile?.length ?? 0, { timeout: 15_000 }).toBe(1)
    let s = await state(request)
    const conversation = s.seeded_conversation_id
    const decision = s.disconnect_reconcile![0]!
    expect(decision.heard_source).toBe("client_playback")
    expect(decision.answer_truncated).toBe(true)
    expect(["rewritten", "pending_until_persisted"]).toContain(decision.action)
    // The stored row becomes the heard prefix (the rewrite runs off the socket's close).
    await expect.poll(async () => rows(await state(request), "assistant"), { timeout: 15_000 })
      .toEqual([expect.any(String)])
    await expect.poll(async () => rows(await state(request), "assistant")[0].length, { timeout: 15_000 })
      .toBeLessThan(DROP_REPLY.length)
    s = await state(request)
    const heard = rows(s, "assistant")[0]
    // Stored as "<played prefix> <marker>", so the model knows the rest was not heard.
    expect(heard.endsWith(` ${TRUNCATION_MARKER}`)).toBe(true)
    const prefix = heard.slice(0, -TRUNCATION_MARKER.length - 1)
    expect(prefix.length).toBeGreaterThan(0)
    expect(DROP_REPLY.startsWith(prefix)).toBe(true)
    expect(decision.truncation_marked).toBe(true)

    await arm(request, { mode: "resume", conversation_id: conversation })
    await page.getByTestId("voice-duplex-start").click()
    await expect.poll(async () => harness.getAttribute("data-assistant-text"), { timeout: 30_000 }).toBe(RESUME_REPLY)
    s = await state(request)
    expect(s.seeded_conversation_id).toBe(conversation)
    const resumed = s.llm_query_events.filter((e) => e.query === RESUME_UTTERANCE)
    expect(resumed).toHaveLength(1)
    // The model is given what was heard, never the unheard tail.
    expect(resumed[0].history).toContain(heard)
    expect(resumed[0].history).not.toContain(DROP_REPLY)
    // No unheard sentence reaches the model in any form, whole or embedded.
    const unheard = DROP_REPLY_SENTENCES.filter((sentence) => !prefix.includes(sentence))
    expect(unheard.length).toBeGreaterThan(0)
    for (const sentence of unheard) {
      expect((resumed[0].history ?? []).filter((m) => m.includes(sentence)), sentence).toEqual([])
    }
    expect(rows(s, "user")).toEqual([USER_UTTERANCE, RESUME_UTTERANCE])
    expect(rows(s, "assistant")).toEqual([heard, RESUME_REPLY])
    expect(rows(s, "assistant")).not.toContain(DROP_REPLY)
    expect(Number(await harness.getAttribute("data-stale-audio-frames"))).toBe(0)
    expect(s.external_egress ?? []).toEqual([])
    await record("reconnect_drop", s, {
      heard_prefix_chars: prefix.length,
      reply_chars: DROP_REPLY.length,
      decision: { action: decision.action, heard_source: decision.heard_source, audio_binding: decision.audio_binding },
    })
  })
})
