/*
 * Driving mode audio on the phone (FRONT-007 D1): microphone frames in the shape Voice's contract asks
 * for (16 kHz mono PCM16, base64, in short frames) and playback of the reply audio it sends back.
 * Behind the gate: nothing in the app imports this file.
 *
 * Nothing here records to storage, retries or replays. Capture hands each frame to the caller as it
 * is made and keeps nothing. Stopping releases the microphone. The player keeps only what is queued
 * to play now. Flushing drops it, and it reports when playout starts and drains, because the
 * contract says queued audio can outlast the server's "stopped speaking" marker.
 */

export const MIC_RATE = 16000
/** 20 ms at 16 kHz. */
export const FRAME_SAMPLES = 320

/** Mono float samples at `inRate` to PCM16 at `outRate`, by averaging each output sample's span. */
export function downsampleToPcm16(input: Float32Array, inRate: number, outRate = MIC_RATE): Int16Array {
  if (!(inRate > 0) || !(outRate > 0) || outRate > inRate) throw new Error("unsupported sample rate")
  const ratio = inRate / outRate
  const out = new Int16Array(Math.floor(input.length / ratio))
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio)
    const end = Math.min(input.length, Math.floor((i + 1) * ratio))
    let sum = 0
    for (let j = start; j < end; j++) sum += input[j]
    const v = Math.max(-1, Math.min(1, sum / Math.max(1, end - start)))
    out[i] = v < 0 ? Math.round(v * 0x8000) : Math.round(v * 0x7fff)
  }
  return out
}

export function pcm16ToBase64(pcm: Int16Array): string {
  const bytes = new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength)
  let s = ""
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(s)
}

/** Base64 PCM16 (little-endian) to float samples; null for anything that isn't whole 16-bit samples. */
export function base64ToFloat(b64: string): Float32Array | null {
  let bin: string
  try { bin = atob(b64) } catch { return null }
  if (bin.length % 2 !== 0) return null
  const out = new Float32Array(bin.length / 2)
  for (let i = 0; i < out.length; i++) {
    const lo = bin.charCodeAt(2 * i)
    const hi = bin.charCodeAt(2 * i + 1)
    let v = (hi << 8) | lo
    if (v & 0x8000) v -= 0x10000
    out[i] = v / (v < 0 ? 0x8000 : 0x7fff)
  }
  return out
}

/** Collects PCM16 into fixed frames; a partial frame waits for more and is dropped on reset. */
export function createFramer(onFrame: (b64: string) => void, size = FRAME_SAMPLES) {
  let pending = new Int16Array(0)
  return {
    push(pcm: Int16Array) {
      const all = new Int16Array(pending.length + pcm.length)
      all.set(pending)
      all.set(pcm, pending.length)
      let at = 0
      for (; at + size <= all.length; at += size) onFrame(pcm16ToBase64(all.slice(at, at + size)))
      pending = all.slice(at)
    },
    reset() { pending = new Int16Array(0) },
  }
}

type Ctx = Pick<AudioContext, "sampleRate" | "currentTime" | "destination" | "close" | "createBuffer" | "createBufferSource"> & {
  createMediaStreamSource?: AudioContext["createMediaStreamSource"]
  createScriptProcessor?: AudioContext["createScriptProcessor"]
  resume?: () => Promise<void>
}

export type MicCapture = { stop: () => void }

/**
 * Starts the microphone and sends 20 ms frames until stopped. Resolves null when the microphone
 * isn't available or allowed, having released anything it opened.
 */
export async function startMicCapture(opts: {
  getUserMedia: (c: MediaStreamConstraints) => Promise<MediaStream>
  context: () => Ctx
  onFrame: (b64: string) => void
}): Promise<MicCapture | null> {
  let stream: MediaStream
  try {
    stream = await opts.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
  } catch {
    return null
  }
  let ctx: Ctx | null = null
  try {
    ctx = opts.context()
    if (!ctx.createMediaStreamSource || !ctx.createScriptProcessor) throw new Error("no capture")
    const source = ctx.createMediaStreamSource(stream)
    const node = ctx.createScriptProcessor(4096, 1, 1)
    const framer = createFramer(opts.onFrame)
    const rate = ctx.sampleRate
    let live = true
    node.onaudioprocess = (e) => {
      if (live) framer.push(downsampleToPcm16(e.inputBuffer.getChannelData(0), rate))
    }
    source.connect(node)
    node.connect(ctx.destination)
    const c = ctx
    return {
      stop() {
        if (!live) return
        live = false
        node.onaudioprocess = null
        framer.reset()
        try { source.disconnect(); node.disconnect() } catch { /* already disconnected */ }
        stream.getTracks().forEach((t) => t.stop())
        void c.close().catch(() => {})
      },
    }
  } catch {
    stream.getTracks().forEach((t) => t.stop())
    void ctx?.close().catch(() => {})
    return null
  }
}

export type PcmPlayer = {
  enqueue: (a: { pcm16b64: string; sampleRate: number; channels: number }) => boolean
  flush: () => void
  close: () => void
}

/** Plays reply audio back to back; `onPlayout(true)` when it starts, `(false)` when it drains or is flushed. */
export function createPcmPlayer(context: () => Ctx, onPlayout: (active: boolean) => void): PcmPlayer {
  let ctx: Ctx | null = null
  let next = 0
  const playing = new Set<AudioBufferSourceNode>()
  const settle = () => { if (playing.size === 0) onPlayout(false) }
  return {
    enqueue(a) {
      if (a.channels !== 1 || !(a.sampleRate >= 8000 && a.sampleRate <= 48000)) return false
      const samples = base64ToFloat(a.pcm16b64)
      if (!samples || samples.length === 0) return false
      ctx ??= context()
      void ctx.resume?.()
      const buf = ctx.createBuffer(1, samples.length, a.sampleRate)
      buf.getChannelData(0).set(samples)
      const src = ctx.createBufferSource()
      src.buffer = buf
      src.connect(ctx.destination)
      const at = Math.max(ctx.currentTime, next)
      next = at + samples.length / a.sampleRate
      const first = playing.size === 0
      playing.add(src)
      src.onended = () => { if (playing.delete(src)) settle() }
      src.start(at)
      if (first) onPlayout(true)
      return true
    },
    flush() {
      const had = playing.size > 0
      for (const src of playing) { src.onended = null; try { src.stop() } catch { /* not started */ } }
      playing.clear()
      next = 0
      if (had) onPlayout(false)
    },
    close() {
      this.flush()
      void ctx?.close().catch(() => {})
      ctx = null
    },
  }
}
