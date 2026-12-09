/**
 * AudioWorklet playback for streamed voice PCM (Pipecat / ElevenLabs).
 *
 * Replaces one AudioBufferSourceNode per 40 ms chunk. Chunks are resampled
 * here as one continuous stream to the context rate, so there is no per-chunk
 * resampler edge (on a 44.1 kHz context the old path doubled one frame at every
 * chunk boundary: a click 25 times a second), and playout runs on the audio
 * thread from a queue with fades on underrun and flush.
 *
 * Messages in:  { type: "pcm", pcm: Int16Array, sampleRate, seq, epoch } | { type: "flush", epoch } | { type: "dispose" }
 * Messages out: { type: "started", frame, epoch } | { type: "active", active, underruns, seq }
 *               | { type: "progress", epoch, played, frame }
 *
 * `seq` echoes the last pcm message processed, so the main thread can ignore an
 * "inactive" report that was overtaken by audio it has already posted.
 *
 * `progress` counts output frames of real audio played (never the silence of
 * an underrun or a flush fade) since the flush that started `epoch`, about every
 * 25 ms while playing and once at each flush. The main thread turns it into the
 * played milliseconds it reports per reply to the server.
 */
import { PcmPlayoutQueue, StreamingResampler, int16ArrayToFloat, normalizeVoicePcmRate } from "./voice-dsp.js?v=10"

class GravitrePcmPlayerProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super()
    const opts = (options && options.processorOptions) || {}
    this.queue = new PcmPlayoutQueue({ sampleRate, ...opts })
    this.resampler = null
    this.disposed = false
    this.active = false
    this.seq = 0
    this.epoch = 0
    this.highestReply = -1
    this.cancelledThrough = -1
    this.epochBase = 0
    this.lastProgress = 0
    this.progressFrames = Math.max(128, Math.round(0.025 * sampleRate))
    this.renderFrame = -1
    this.renderEpoch = -1
    this.renderQuantum = null
    this.port.onmessage = (event) => this.onMessage(event.data)
  }

  onMessage(msg) {
    if (this.disposed || !msg || typeof msg !== "object") return
    if (msg.type === "pcm") {
      // Reject stale, future, malformed and duplicate packets before touching DSP.
      if (msg.epoch !== this.epoch || !Number.isSafeInteger(msg.seq) || msg.seq <= this.seq) return
      if (!(msg.pcm instanceof Int16Array) || msg.pcm.length === 0) return
      const inRate = normalizeVoicePcmRate(msg.sampleRate)
      if (inRate === null) return
      if (msg.replyId !== undefined) {
        if (!Number.isSafeInteger(msg.replyId) || msg.replyId < this.highestReply || msg.replyId <= this.cancelledThrough) return
        // Progress is attributed to the local epoch. Until a flush retires
        // its reply, accepting a different id would mix both replies in it.
        if (this.highestReply > this.cancelledThrough && msg.replyId !== this.highestReply) return
        this.highestReply = msg.replyId
      } else if (this.highestReply >= 0) return
      this.seq = msg.seq
      if (!this.resampler || this.resampler.inRate !== inRate) {
        this.resampler = new StreamingResampler(inRate, sampleRate)
      }
      const samples = this.resampler.process(int16ArrayToFloat(msg.pcm))
      this.queue.push(samples, currentFrame)
      this.reportActive()
    } else if (msg.type === "flush") {
      if (!Number.isSafeInteger(msg.epoch) || msg.epoch <= this.epoch) return
      this.cancelledThrough = Math.max(this.cancelledThrough, this.highestReply, Number.isSafeInteger(msg.cancelledThrough) ? msg.cancelledThrough : -1)
      this.queue.flush()
      if (this.resampler) this.resampler.reset()
      this.epoch = msg.epoch
      // A repeated callback may arrive at the old frame boundary. Never
      // replay a quantum rendered before this cancellation.
      this.renderEpoch = -1
      this.epochBase = this.queue.playedFrames
      this.lastProgress = 0
      this.reportProgress()
      this.reportActive()
    } else if (msg.type === "dispose") {
      this.disposed = true
      // Session end is terminal, not a barge-in fade. Drop any queued and
      // cached PCM even if the browser delays releasing the processor.
      this.port.onmessage = null
      this.queue = null
      this.resampler = null
      this.renderQuantum = null
    }
  }

  reportProgress() {
    const played = this.queue.playedFrames - this.epochBase
    this.lastProgress = played
    this.port.postMessage({ type: "progress", epoch: this.epoch, played, frame: currentFrame, underruns: this.queue.underruns, buffered_frames: this.queue.buffered, rebuffer_events: this.queue.rebufferEvents, rebuffer_frames: this.queue.rebufferFrames })
  }

  reportActive() {
    const active = this.queue.isActive()
    if (active === this.active) return
    this.active = active
    this.port.postMessage({ type: "active", active, underruns: this.queue.underruns, seq: this.seq, epoch: this.epoch, buffered_frames: this.queue.buffered })
  }

  process(_inputs, outputs) {
    if (this.disposed) return false
    const out = outputs[0] && outputs[0][0]
    if (!out?.length) return true
    const frame = currentFrame
    if (this.renderQuantum && frame < this.renderFrame + this.renderQuantum.length) {
      // A second callback for the same render position is not another moment
      // of playback. Do not consume the next speech block, advance progress,
      // re-prime the queue, or re-announce a start on that callback.
      if (frame === this.renderFrame && this.renderEpoch === this.epoch && out.length === this.renderQuantum.length) {
        out.set(this.renderQuantum)
      } else {
        // Reject backwards/overlapping callbacks and stale cached speech.
        out.fill(0)
      }
      for (let c = 1; c < outputs[0].length; c++) outputs[0][c].set(out)
      return true
    }
    // Do not flush/resample-with-zero-padding when a temporary PCM delivery
    // gap empties the playout queue. StreamingResampler.flush() resets its
    // filter/phase history, so the next chunk of the *same* TTS reply would
    // be treated as a fresh waveform, creating an artificial speech boundary.
    // The queue already fades a true underrun and re-primes on recovery.
    // Retain the sub-millisecond FIR lookahead until the next PCM message;
    // an explicit barge-in flush still resets the resampler below.
    const { started, startedFrame } = this.queue.process(out, frame)
    if (!this.renderQuantum || this.renderQuantum.length !== out.length) this.renderQuantum = new Float32Array(out.length)
    this.renderQuantum.set(out)
    this.renderFrame = frame
    this.renderEpoch = this.epoch
    for (let c = 1; c < outputs[0].length; c++) outputs[0][c].set(out)
    // Startup can occur inside a quantum. Use its first played frame, not
    // the time of earlier silence (or the previous reply's flush fade).
    if (startedFrame != null) this.port.postMessage({ type: "started", frame: startedFrame, epoch: this.epoch })
    const played = this.queue.playedFrames - this.epochBase
    if (played > this.lastProgress && (started || played - this.lastProgress >= this.progressFrames || !this.queue.isActive())) {
      this.reportProgress()
    }
    this.reportActive()
    return true
  }
}

registerProcessor("gravitre-pcm-player", GravitrePcmPlayerProcessor)

