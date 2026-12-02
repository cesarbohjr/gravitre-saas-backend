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
} from "@/public/voice-worklets/voice-dsp.js"
import { createPcmJitterState, schedulePcmStart } from "@/lib/voice-pcm-jitter"
import { VOICE_PCM_PLAYER_PROCESSOR, loadVoiceWorklets } from "@/lib/voice-worklets"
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

export type AcceptanceStartupTrace = {
  type: "startup_trace"
  epoch: number
  decision: { frame: number; reason: "reserve_ready" | "timeout"; buffered: number; lead: number; waited: number }
  admissions: Array<{ seq: number; postedFrame: number; admittedFrame: number; frames: number }>
  truncated: boolean
}

export type VoicePcmPlayerOptions = {
  /** Synthetic-only, bounded and content-free. Never used by the application. */
  onAcceptanceStartupTrace?: (trace: AcceptanceStartupTrace) => void
  /** Where audio goes; defaults to ctx.destination. */
  destination?: AudioNode
  /** Explicit isolated comparison only; default remains fixed control. */
  acceptanceBufferPolicy?: "baseline" | "fixed" | "adaptive"
  /** Enable only in the synthetic adaptive comparison arm. */
  acceptanceGuardedStartupTimeout?: boolean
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

/** Most a worklet player extrapolates past its last progress report (s). */
export const PLAYED_EXTRAPOLATION_MAX_S = 0.1

export async function createVoicePcmPlayer(
  ctx: AudioContext,
  options: VoicePcmPlayerOptions = {},
): Promise<VoicePcmPlayer> {
  if (await loadVoiceWorklets(ctx)) {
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

/** Requires loadVoiceWorklets(ctx) to have resolved true. */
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
  const onStartupTrace = options.onAcceptanceStartupTrace
  const node = new AudioWorkletNode(ctx, VOICE_PCM_PLAYER_PROCESSOR, {
    numberOfInputs: 0,
    numberOfOutputs: 1,
    outputChannelCount: [1],
    processorOptions: { flushFadeS: PCM_FLUSH_FADE_S, initialLeadS, maxLeadS, adaptiveStartup: policy === "adaptive", acceptanceGuardedStartupTimeout: policy === "adaptive" && options.acceptanceGuardedStartupTimeout === true, acceptanceStartupTrace: Boolean(onStartupTrace) },
  })
  // Overlap ducking sits after the player, so it lowers what is already queued.
  const duck = createDuckControl(ctx, options.destination ?? ctx.destination, options.acceptanceOutputTap)
  node.connect(duck.input)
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
  let progressAt: number | null = null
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
    if (msg?.type === "startup_trace") {
      // A synthetic capture includes the completed epoch even if flush raced
      // the port response. Do not use this trace for player state.
      try { onStartupTrace?.(event.data as AcceptanceStartupTrace) } catch { /* diagnostic only */ }
      return
    }
    if (msg?.type === "progress") {
      if (msg.epoch !== epoch || typeof msg.played !== "number") return
      diagnostics.noteQueue(msg.underruns, typeof msg.buffered_frames === "number" ? msg.buffered_frames / ctx.sampleRate * 1000 : undefined)
      diagnostics.noteRebuffer(msg.rebuffer_events, typeof msg.rebuffer_frames === "number" ? msg.rebuffer_frames / ctx.sampleRate * 1000 : undefined)
      noteRecoveredStarvation(msg.rebuffer_events, msg.rebuffer_frames)
      playedFrames = Math.max(playedFrames, msg.played)
      progressAt = typeof msg.frame === "number" ? msg.frame / ctx.sampleRate : ctx.currentTime
      return
    }
    if (msg?.type === "started") {
      // A start notification already queued before a barge-in can arrive
      // after flush. It must not re-establish the old reply as audible.
      if (msg.epoch !== epoch) return
      const at = typeof msg.frame === "number" ? msg.frame / ctx.sampleRate : ctx.currentTime
      if (!startConfirmed) {
        origin = at
        startConfirmed = true
      }
      note("playback_started")
      options.onStarted?.(at)
    } else if (msg?.type === "active") {
      const next = Boolean(msg.active)
      if (typeof msg.epoch === "number" && msg.epoch !== epoch) return
      if (!next && typeof msg.seq === "number" && msg.seq < posted) return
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
      if (pcm.length === 0) return
      if (!generationFence.accept(replyId)) return
      note("pcm_enqueue", pcm.length, sampleRate || 16000)
      // Copy so the caller's buffer survives the transfer.
      const copy = new Int16Array(pcm)
      if (!active) {
        active = true
        // Until the worklet reports the real start, assume the initial lead.
        if (origin == null) origin = ctx.currentTime + initialLeadS
        options.onActiveChange?.(true)
      }
      posted += 1
      postedSeconds += pcm.length / (sampleRate || 16000)
      node.port.postMessage(
        { type: "pcm", pcm: copy, sampleRate: sampleRate || 16000, seq: posted, epoch, replyId,
          ...(onStartupTrace ? { postedFrame: Math.round(ctx.currentTime * ctx.sampleRate) } : {}) },
        [copy.buffer],
      )
    },
    flush() {
      note("flush")
      diagnostics.flush()
      epoch += 1
      const cancelledThrough = generationFence.flush()
      playedFrames = 0
      progressAt = null
      postedSeconds = 0
      node.port.postMessage({ type: "flush", epoch, cancelledThrough })
      origin = null
      startConfirmed = false
      duck.resetAfterFlush()
    },
    setDuck: (ducked) => {
      if (diagnostics.snapshot().ducked !== ducked) note(ducked ? "duck" : "unduck")
      diagnostics.setDuck(ducked); duck.set(ducked)
    },
    isActive: () => active,
    originTime: () => origin,
    playedSeconds() {
      let seconds = playedFrames / ctx.sampleRate
      if (active && progressAt != null) {
        // Between reports (~50 ms apart) assume playback kept going, briefly.
        seconds += Math.min(PLAYED_EXTRAPOLATION_MAX_S, Math.max(0, ctx.currentTime - progressAt))
      }
      return Math.max(0, Math.min(postedSeconds, seconds))
    },
    dispose() {
      try {
        node.port.postMessage({ type: "dispose" })
        node.port.onmessage = null
        node.disconnect()
        duck.dispose()
      } catch {
        /* ignore */
      }
    },
  }
}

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
  let sources: AudioBufferSourceNode[] = []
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
      if (pcm.length === 0 || !generationFence.accept(replyId)) return
      const inRate = sampleRate || 16000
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
      if (sources.length === 0) setActive(true)
      sources.push(src)
      note("playback_started")
      options.onStarted?.(startFrame / rate)
      src.onended = () => {
        const before = sources.length
        sources = sources.filter((s) => s !== src)
        if (before > 0 && sources.length === 0) setActive(false)
      }
    },
    flush() {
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
      for (const src of oldSources) {
        src.onended = null
        try {
          src.stop(now + PCM_FLUSH_FADE_S + 0.005)
        } catch {
          /* ignore */
        }
      }
      setTimeout(() => {
        try {
          old.disconnect()
        } catch {
          /* ignore */
        }
      }, (PCM_FLUSH_FADE_S + 0.05) * 1000)
      out = ctx.createGain()
      out.connect(destination)
      const wasActive = oldSources.length > 0
      sources = []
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
      if (diagnostics.snapshot().ducked !== ducked) note(ducked ? "duck" : "unduck")
      diagnostics.setDuck(ducked); duck.set(ducked)
    },
    isActive: () => sources.length > 0,
    originTime: () => origin,
    playedSeconds() {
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
      for (const src of sources) {
        src.onended = null
        try {
          src.stop()
        } catch {
          /* ignore */
        }
      }
      sources = []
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
  gain.connect(destination)
  // Mirror the final, post-duck signal only when a deliberately supplied
  // acceptance tap exists. No automatic recording, persistence or upload.
  if (acceptanceOutputTap) gain.connect(acceptanceOutputTap)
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


