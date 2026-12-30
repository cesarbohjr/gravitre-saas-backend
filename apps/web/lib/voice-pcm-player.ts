/**
 * Streamed voice PCM playback (Pipecat replies).
 *
 * Preferred: an AudioWorklet player (public/voice-worklets/pcm-player-processor.js)
 * that resamples the reply as one continuous stream and plays it from a queue on
 * the audio thread, with fades on underrun and on flush.
 *
 * Fallback (no AudioWorklet): scheduled AudioBufferSourceNodes, but resampled
 * here to the context rate and scheduled on an integer frame cursor. Creating
 * each 24 kHz chunk as its own AudioBuffer and letting the browser resample it
 * is what clicked: Chromium resamples every buffer on its own, and on a
 * 44.1 kHz context each buffer's last output frame overlapped the next
 * buffer's first, doubling one sample at every 40 ms boundary.
 */

import {
  StreamingResampler,
  int16ArrayToFloat,
  normalizeVoicePcmRate,
} from "@/public/voice-worklets/voice-dsp.js"
import { createPcmJitterState, schedulePcmStart } from "@/lib/voice-pcm-jitter"
import { PCM_WORKLET_MODULE, VOICE_PCM_PLAYER_PROCESSOR, loadVoiceWorklet } from "@/lib/voice-worklets"
import { rampDuckGain, resetDuckGainAt } from "@/lib/voice-overlap-duck"
import { createPlaybackGenerationFence } from "@/lib/voice-generation-fence"
import { createPcmDiagnostics, type PcmPlaybackDiagnostics } from "@/lib/voice-pcm-diagnostics"

/** Fade applied when playback is cut (barge-in, stop), instead of a hard stop. */
export const PCM_FLUSH_FADE_S = 0.012

/**
 * Voice 3.0 branch candidate: the 120 ms baseline starved on 300 ms jitter
 * at real-time pacing in hosted Chromium. This bounded reserve is provisional
 * until paired live first-audio and listening gates pass; no production rollout.
 */
export const PCM_WORKLET_CANDIDATE_LEAD_S = 0.26
export const PCM_WORKLET_CANDIDATE_MAX_LEAD_S = 0.40
/**
 * Speech is sent as fast as it plays, so waiting out the lead left this much in hand.
 * A reply starts as soon as it has it: the server sends a little more at once (browser_audio_pace.py).
 */
export const PCM_WORKLET_READY_S = PCM_WORKLET_CANDIDATE_LEAD_S

export type VoicePcmPlayerKind = "worklet" | "buffer-source"

/** Same-clock metadata for consented acceptance sessions; never PCM or text. */
export type AcousticTimingEvent = {
  event: "pcm_enqueue" | "playback_started" | "duck" | "unduck" | "flush" | "rebuffer" | "transport_audio_received" | "server_bot_speaking" | "server_reply_announced" | "server_speech_duck" | "server_speech_unduck" | "server_interrupted"
  monotonic_ms: number
  audio_context_s: number
  reply_id?: number
  pcm_frames?: number
  pcm_sample_rate?: number
  rebuffer_events?: number
  rebuffer_ms?: number
  buffered_ms?: number
}

export type VoicePcmPlayerOptions = {
  /** Where audio goes; defaults to ctx.destination. */
  destination?: AudioNode
  /** Explicit isolated comparison only; default remains fixed control. */
  acceptanceBufferPolicy?: "baseline" | "fixed" | "adaptive"
  /**
   * Explicit acceptance-test output tap, AFTER overlap ducking. Must be an
   * AudioNode in the same AudioContext (e.g. a MediaStreamDestination).
   * Undefined by default: no audio samples are recorded or copied.
   */
  acceptanceOutputTap?: AudioNode
  /** Optional bounded metadata sink for consented acceptance tests. */
  onAcousticTiming?: (observation: AcousticTimingEvent) => void
  /** Audible playback started (first frame of a reply, or after an underrun). */
  onStarted?: (ctxTime: number) => void
  /** Whether anything is queued or playing changed. */
  onActiveChange?: (active: boolean) => void
}

export type VoicePcmPlayer = {
  readonly kind: VoicePcmPlayerKind
  /** Content-free lifetime counters; optional for older/test players. */
  diagnostics?: () => PcmPlaybackDiagnostics
  /** Queue PCM16 mono. Throws if the browser refuses to schedule it. */
  enqueue: (pcm: Int16Array, sampleRate: number, replyId?: number) => void
  /** Fade out and drop everything queued (barge-in). Also ends any duck. */
  flush: () => void
  /**
   * Duck (true) or restore (false) the output level while an overlapping user
   * turn is classified (speech.duck / speech.unduck). Audio keeps playing.
   */
  setDuck: (ducked: boolean) => void
  isActive: () => boolean
  /** Context time the first audio since the last flush started at, if any. */
  originTime: () => number | null
  /**
   * Seconds of reply audio actually played since the last flush: real audio
   * only, never underrun gaps or the flush fade. Feeds the per-reply
   * playback.progress reports the server uses to cut history to what was heard.
   */
  playedSeconds: () => number
  dispose: () => void
}

export async function createVoicePcmPlayer(
  ctx: AudioContext,
  options: VoicePcmPlayerOptions = {},
): Promise<VoicePcmPlayer> {
  if (await loadVoiceWorklet(ctx, PCM_WORKLET_MODULE)) {
    try {
      return createWorkletPcmPlayer(ctx, options)
    } catch (err) {
      if (typeof console !== "undefined") {
        console.warn("[gravitre-voice] PCM worklet player failed, using fallback", err)
      }
    }
  }
  return createBufferSourcePcmPlayer(ctx, options)
}

/** Requires the playback worklet module to be registered. */
export function createWorkletPcmPlayer(
  ctx: AudioContext,
  options: VoicePcmPlayerOptions = {},
): VoicePcmPlayer {
  const diagnostics = createPcmDiagnostics("worklet", () => ctx.currentTime)
  const note = (event: AcousticTimingEvent["event"], pcmFrames?: number, pcmSampleRate?: number) => {
    if (!options.onAcousticTiming) return
    try {
      options.onAcousticTiming({
        event, monotonic_ms: performance.now(), audio_context_s: ctx.currentTime,
        ...(pcmFrames === undefined ? {} : { pcm_frames: pcmFrames, pcm_sample_rate: pcmSampleRate }),
      })
    } catch { /* diagnostic hooks may never interrupt audio */ }
  }
  const policy = options.acceptanceBufferPolicy ?? "fixed"
  const initialLeadS = policy === "fixed" ? PCM_WORKLET_CANDIDATE_LEAD_S : 0.12
  const maxLeadS = policy === "baseline" ? 0.32 : policy === "adaptive" ? 0.48 : PCM_WORKLET_CANDIDATE_MAX_LEAD_S
  const node = new AudioWorkletNode(ctx, VOICE_PCM_PLAYER_PROCESSOR, {
    numberOfInputs: 0,
    numberOfOutputs: 1,
    outputChannelCount: [1],
    processorOptions: { flushFadeS: PCM_FLUSH_FADE_S, initialLeadS, readyS: policy === "fixed" ? PCM_WORKLET_READY_S : undefined, maxLeadS, adaptiveStartup: policy === "adaptive" },
  })
  // Overlap ducking sits after the player, so it lowers what is already queued.
  let duck: ReturnType<typeof createDuckControl> | undefined
  try {
    duck = createDuckControl(ctx, options.destination ?? ctx.destination, options.acceptanceOutputTap)
    node.connect(duck.input)
  } catch (error) {
    try { node.disconnect() } catch { /* graph might not be connected */ }
    try { node.port.close() } catch { /* graph may already be closed */ }
    duck?.dispose()
    throw error
  }
  const output = duck
  let disposed = false
  let active = false
  let origin: number | null = null
  // enqueue sets a provisional start for scheduling. The first worklet
  // started event is authoritative for playback timing within this epoch.
  let startConfirmed = false
  // Sequence of the last pcm message posted; the worklet echoes the last one it
  // processed. An "inactive" report from before audio we already posted (e.g. the
  // end of a barge-in flush fade) is stale and must not end the reply.
  let posted = 0
  // Played-audio accounting, per flush epoch (the worklet restarts its count
  // at each flush and tags reports with the epoch it belongs to).
  let epoch = 0
  const generationFence = createPlaybackGenerationFence()
  let playedFrames = 0
  let lastProgressFrame: number | null = null
  let postedSeconds = 0
  let lastReportedRebuffer = 0
  const noteRecoveredStarvation = (count: unknown, frames: unknown) => {
    if (!options.onAcousticTiming) return
    if (typeof count !== "number" || !Number.isSafeInteger(count) || count <= lastReportedRebuffer) return
    if (typeof frames !== "number" || !Number.isFinite(frames) || frames < 0) return
    lastReportedRebuffer = count
    try {
      options.onAcousticTiming({
        event: "rebuffer", monotonic_ms: performance.now(), audio_context_s: ctx.currentTime,
        rebuffer_events: count, rebuffer_ms: Math.round(frames / ctx.sampleRate * 1000),
        buffered_ms: diagnostics.snapshot().buffered_ms,
      })
    } catch { /* optional diagnostics cannot block audio */ }
  }
  node.port.onmessage = (event: MessageEvent) => {
    // An event already queued by the browser cannot outlive this session.
    if (disposed) return
    const msg = event.data as {
      type?: string
      active?: boolean
      frame?: number
      seq?: number
      epoch?: number
      played?: number
      underruns?: number
      buffered_frames?: number
      rebuffer_events?: number
      rebuffer_frames?: number
    }
    if (msg?.type === "progress") {
      if (msg.epoch !== epoch || typeof msg.played !== "number"
          || !Number.isSafeInteger(msg.played) || msg.played < 0) return
      diagnostics.noteQueue(msg.underruns, typeof msg.buffered_frames === "number" ? msg.buffered_frames / ctx.sampleRate * 1000 : undefined)
      diagnostics.noteRebuffer(msg.rebuffer_events, typeof msg.rebuffer_frames === "number" ? msg.rebuffer_frames / ctx.sampleRate * 1000 : undefined)
      noteRecoveredStarvation(msg.rebuffer_events, msg.rebuffer_frames)
      // An impossible acknowledgement is not evidence for all queued
      // frames. Validate the count and renderer clock together before
      // changing the heard boundary; never interpolate from elapsed time.
      const postedFrames = Math.round(postedSeconds * ctx.sampleRate)
      if (msg.played < playedFrames || msg.played > postedFrames ||
          typeof msg.frame !== "number" || !Number.isSafeInteger(msg.frame) || msg.frame < 0 ||
          (lastProgressFrame !== null && msg.frame < lastProgressFrame)) return
      playedFrames = msg.played
      lastProgressFrame = msg.frame
      return
    }
    if (msg?.type === "started") {
      // Do not resurrect a cancelled reply or synthesize a start timestamp.
      if (msg.epoch !== epoch || !postedSeconds || typeof msg.frame !== "number"
          || !Number.isSafeInteger(msg.frame) || msg.frame < 0) return
      const at = msg.frame / ctx.sampleRate
      if (!startConfirmed) {
        origin = at
        startConfirmed = true
      }
      note("playback_started")
      options.onStarted?.(at)
    } else if (msg?.type === "active") {
      if (msg.epoch !== epoch || typeof msg.active !== "boolean"
          || typeof msg.seq !== "number" || !Number.isSafeInteger(msg.seq)
          || msg.seq !== posted) return
      const next = msg.active
      diagnostics.noteQueue(msg.underruns, typeof msg.buffered_frames === "number" ? msg.buffered_frames / ctx.sampleRate * 1000 : undefined)
      diagnostics.noteRebuffer(msg.rebuffer_events, typeof msg.rebuffer_frames === "number" ? msg.rebuffer_frames / ctx.sampleRate * 1000 : undefined)
      noteRecoveredStarvation(msg.rebuffer_events, msg.rebuffer_frames)
      if (next === active) return
      active = next
      options.onActiveChange?.(next)
    }
  }
  return {
    kind: "worklet",
    diagnostics: () => diagnostics.snapshot(),
    enqueue(pcm, sampleRate, replyId) {
      if (disposed || !pcm.length || !generationFence.allows(replyId)) return
      const rate = normalizeVoicePcmRate(sampleRate)
      if (rate === null) return
      const copy = new Int16Array(pcm)
      const seq = posted + 1
      // A failed transfer must not advance the sequence, generation or budget.
      node.port.postMessage({ type: "pcm", pcm: copy, sampleRate: rate, seq, epoch, replyId }, [copy.buffer])
      generationFence.accept(replyId)
      posted = seq
      postedSeconds += pcm.length / rate
      if (!active) {
        active = true
        if (origin == null) origin = ctx.currentTime + initialLeadS
        options.onActiveChange?.(true)
      }
      note("pcm_enqueue", pcm.length, rate)
    },
    flush() {
      if (disposed) return
      note("flush")
      diagnostics.flush()
      epoch += 1
      const cancelledThrough = generationFence.flush()
      playedFrames = 0
      lastProgressFrame = null
      postedSeconds = 0
      node.port.postMessage({ type: "flush", epoch, cancelledThrough })
      origin = null
      startConfirmed = false
      output.resetAfterFlush()
    },
    setDuck: (ducked) => {
      if (disposed) return
      if (diagnostics.snapshot().ducked !== ducked) note(ducked ? "duck" : "unduck")
      diagnostics.setDuck(ducked); output.set(ducked)
    },
    isActive: () => !disposed && active,
    originTime: () => origin,
    playedSeconds() {
      // The server uses this as the heard boundary when it trims a reply on
      // interruption. Context time can advance while the queue is empty or
      // re-priming; only count frames confirmed by the current worklet epoch.
      return Math.min(postedSeconds, playedFrames / ctx.sampleRate)
    },
    dispose() {
      if (disposed) return
      disposed = true
      active = false
      origin = null
      startConfirmed = false
      playedFrames = 0
      lastProgressFrame = null
      postedSeconds = 0
      node.port.onmessage = null
      try { node.port.postMessage({ type: "dispose" }) } catch { /* port may be closed */ }
      try { node.port.close() } catch { /* port may be closed */ }
      try { node.disconnect() } catch { /* graph may already be disconnected */ }
      output.dispose()
    },
  }
}

export { normalizeVoicePcmRate } from "@/public/voice-worklets/voice-dsp.js"

/** AudioBufferSourceNode fallback for browsers without AudioWorklet. */
export function createBufferSourcePcmPlayer(
  ctx: AudioContext,
  options: VoicePcmPlayerOptions = {},
): VoicePcmPlayer {
  const diagnostics = createPcmDiagnostics("buffer-source", () => ctx.currentTime)
  const note = (event: AcousticTimingEvent["event"], pcmFrames?: number, pcmSampleRate?: number) => {
    if (!options.onAcousticTiming) return
    try {
      options.onAcousticTiming({
        event, monotonic_ms: performance.now(), audio_context_s: ctx.currentTime,
        ...(pcmFrames === undefined ? {} : { pcm_frames: pcmFrames, pcm_sample_rate: pcmSampleRate }),
      })
    } catch { /* diagnostic hooks may never interrupt audio */ }
  }
  const generationFence = createPlaybackGenerationFence()
  let lifetimeUnderruns = 0
  const duck = createDuckControl(ctx, options.destination ?? ctx.destination, options.acceptanceOutputTap)
  const destination = duck.input
  const rate = ctx.sampleRate
  let out = ctx.createGain()
  out.connect(destination)
  let sources = new Map<AudioBufferSourceNode, number>()
  let disposed = false
  // A barge-in leaves only already-playing sources to fade. Retain them
  // until their cleanup so terminal disposal can stop the fade immediately.
  const retiring = new Map<GainNode, {
    sources: Map<AudioBufferSourceNode, number>
    timeout: ReturnType<typeof setTimeout>
  }>()
  let resampler: StreamingResampler | null = null
  let jitter = createPcmJitterState()
  /** Next start position in output frames; integer so chunks abut exactly. */
  let nextFrame = 0
  let origin: number | null = null
  let fadeInPending = true
  const fadeFrames = Math.max(1, Math.round(0.004 * rate))
  // Buffers scheduled since the last flush, for playedSeconds(); fully played
  // ones are folded into playedDoneS.
  let scheduled: Array<{ start: number; dur: number }> = []
  let playedDoneS = 0

  const setActive = (next: boolean) => options.onActiveChange?.(next)

  return {
    kind: "buffer-source",
    diagnostics: () => {
      diagnostics.noteQueue(lifetimeUnderruns, Math.max(0, nextFrame / rate - ctx.currentTime) * 1000)
      return diagnostics.snapshot()
    },
    enqueue(pcm, sampleRate, replyId) {
      if (disposed) return
      const inRate = normalizeVoicePcmRate(sampleRate)
      if (inRate === null || pcm.length === 0 || !generationFence.accept(replyId)) return
      note("pcm_enqueue", pcm.length, inRate)
      if (!resampler || resampler.inRate !== inRate) resampler = new StreamingResampler(inRate, rate)
      const samples = resampler.process(int16ArrayToFloat(pcm))
      if (samples.length === 0) return
      const beforeUnderruns = jitter.underruns
      const startAt = schedulePcmStart(jitter, ctx.currentTime, nextFrame / rate, performance.now())
      lifetimeUnderruns += jitter.underruns - beforeUnderruns
      const startFrame = Math.round(startAt * rate)
      if (startFrame !== nextFrame) fadeInPending = true
      if (fadeInPending) {
        // Restarting after a gap: ramp in rather than jump to mid-waveform.
        const n = Math.min(fadeFrames, samples.length)
        for (let i = 0; i < n; i++) samples[i] *= (i + 1) / (n + 1)
        fadeInPending = false
      }
      const buf = ctx.createBuffer(1, samples.length, rate)
      buf.copyToChannel(samples, 0)
      const src = ctx.createBufferSource()
      src.buffer = buf
      src.connect(out)
      src.start(startFrame / rate)
      scheduled.push({ start: startFrame / rate, dur: samples.length / rate })
      if (origin == null) origin = startFrame / rate
      nextFrame = startFrame + samples.length
      const wasInactive = sources.size === 0
      sources.set(src, startFrame / rate)
      if (wasInactive) setActive(true)
      note("playback_started")
      options.onStarted?.(startFrame / rate)
      src.onended = () => {
        if (sources.delete(src) && sources.size === 0) setActive(false)
      }
    },
    flush() {
      if (disposed) return
      note("flush")
      diagnostics.flush()
      generationFence.flush()
      const old = out
      const oldSources = sources
      const now = ctx.currentTime
      try {
        old.gain.setValueAtTime(old.gain.value, now)
        old.gain.linearRampToValueAtTime(0, now + PCM_FLUSH_FADE_S)
      } catch {
        /* ignore */
      }
      for (const [src, startAt] of oldSources) {
        src.onended = null
        // Fade only a source that was already playing. A future source
        // starting during the fade would introduce cancelled-generation audio.
        const alreadyStarted = startAt < now
        try {
          src.stop(alreadyStarted ? now + PCM_FLUSH_FADE_S + 0.005 : now)
        } catch {
          /* ignore */
        }
        if (!alreadyStarted) {
          try { src.disconnect() } catch { /* may already be detached */ }
        }
      }
      const timeout = setTimeout(() => {
        retiring.delete(old)
        try {
          old.disconnect()
        } catch {
          /* ignore */
        }
      }, (PCM_FLUSH_FADE_S + 0.05) * 1000)
      retiring.set(old, { sources: oldSources, timeout })
      out = ctx.createGain()
      out.connect(destination)
      const wasActive = oldSources.size > 0
      sources = new Map()
      resampler?.reset()
      jitter = createPcmJitterState()
      nextFrame = 0
      origin = null
      fadeInPending = true
      scheduled = []
      playedDoneS = 0
      duck.resetAfterFlush()
      if (wasActive) setActive(false)
    },
    setDuck: (ducked) => {
      if (disposed) return
      if (diagnostics.snapshot().ducked !== ducked) note(ducked ? "duck" : "unduck")
      diagnostics.setDuck(ducked); duck.set(ducked)
    },
    isActive: () => sources.size > 0,
    originTime: () => origin,
    playedSeconds() {
      if (disposed) return 0
      const now = ctx.currentTime
      let partial = 0
      const pending: Array<{ start: number; dur: number }> = []
      for (const item of scheduled) {
        const elapsed = now - item.start
        if (elapsed >= item.dur) playedDoneS += item.dur
        else {
          if (elapsed > 0) partial += elapsed
          pending.push(item)
        }
      }
      scheduled = pending
      return playedDoneS + partial
    },
    dispose() {
      if (disposed) return
      disposed = true
      const stop = (group: Map<AudioBufferSourceNode, number>) => {
        for (const src of group.keys()) {
          src.onended = null
          try { src.stop() } catch { /* already stopped */ }
          try { src.disconnect() } catch { /* already detached */ }
        }
        group.clear()
      }
      stop(sources)
      for (const [gain, previous] of retiring) {
        clearTimeout(previous.timeout)
        stop(previous.sources)
        try { gain.disconnect() } catch { /* already detached */ }
      }
      retiring.clear()
      nextFrame = 0
      origin = null
      scheduled = []
      playedDoneS = 0
      resampler = null
      try {
        out.disconnect()
      } catch {
        /* ignore */
      }
      duck.dispose()
    },
  }
}

/** The output gain stage both players route through for overlap ducking. */
function createDuckControl(ctx: AudioContext, destination: AudioNode, acceptanceOutputTap?: AudioNode) {
  const gain = ctx.createGain()
  try {
    gain.connect(destination)
    // Mirror only a deliberately supplied acceptance tap.
    if (acceptanceOutputTap) gain.connect(acceptanceOutputTap)
  } catch (error) {
    try { gain.disconnect() } catch { /* nothing connected */ }
    throw error
  }
  let ducked = false
  return {
    input: gain as AudioNode,
    set(next: boolean) {
      if (next === ducked) return
      ducked = next
      rampDuckGain(gain.gain, ctx.currentTime, next)
    },
    /** A flush cut the reply: full level again once its fade has finished. */
    resetAfterFlush() {
      if (!ducked) return
      ducked = false
      resetDuckGainAt(gain.gain, ctx.currentTime, ctx.currentTime + PCM_FLUSH_FADE_S)
    },
    dispose() {
      try {
        gain.disconnect()
      } catch {
        /* ignore */
      }
    },
  }
}


