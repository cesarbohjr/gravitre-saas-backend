"use client"

/**
 * Browser-level voice duplex harness — exercises the real useVoiceDuplexSession
 * hook. Gated like other /e2e routes.
 *
 * Two transports, chosen by `?transport=`:
 * - `http` (default): legacy HTTP duplex with a mocked Deepgram socket and
 *   mocked /api/voice fetches.
 * - `pipecat`: the production Pipecat path. Only /api/voice/status is mocked
 *   (to point the client at `?ws=`); the socket is real and talks to the
 *   Pipecat harness server, which runs the production pipeline builder with
 *   fake STT/TTS/LLM providers.
 */

import { useEffect, useRef, useState } from "react"
import { useVoiceDuplexSession } from "@/hooks/use-voice-duplex-session"
import { ORG_STORAGE_KEY } from "@/lib/org-context"
import { createAcousticAcceptanceCapture } from "@/lib/voice-acoustic-acceptance"

type HarnessTransport = "http" | "pipecat"

type HarnessMetrics = {
  pcmBytesSent: number
  wsOpen: boolean
  audioContextState: string
  sessionTurnRequested: boolean
  lastError: string
  sessionReady: boolean
  audioFramesReceived: number
  turnCompleteMessages: number
  interruptedReply: number
  latestAudioReply: number
  staleAudioFrames: number
}

declare global {
  interface Window {
    __voiceDuplexHarness?: HarnessMetrics & {
      submitFinal: (text: string) => void
      suspendOutput?: () => Promise<void>
      resumeOutput?: () => Promise<void>
      outputState?: () => string
      renderedAudibleBlocks?: () => number
      renderWitnessBlocks?: () => number
      renderClockFrame?: () => number | null
      matchedPlaybackDiagnostics?: () => Promise<Record<string, number | boolean | string>>
    }
    __GRAVITRE_VOICE_DUPLEX_HARNESS?: boolean
  }
}

const WITNESS_MODULE = `
class Capture extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.inline = options.processorOptions?.inline === true;
    this.sequence = 0;
  }
  process(inputs, outputs) {
    const output = outputs[0][0]
    const length = output.length
    const src = inputs[0]?.[0]
    const pcm = new Int16Array(length)
    for (let i = 0; i < length; i++) {
      const sample = src?.[i] ?? 0
      if (this.inline) output[i] = sample
      pcm[i] = Math.round(Math.max(-1, Math.min(1, sample)) * 32767)
    }
    const clock = this.inline
      ? { sequence: this.sequence++, renderTime: currentTime, inputFrames: src?.length ?? 0 }
      : {}
    this.port.postMessage({ startFrame: currentFrame, pcm, ...clock }, [pcm.buffer])
    return true
  }
}
registerProcessor("gravitre-acceptance-witness", Capture)
`
type WitnessClock = { sequence: number; renderTime: number; inputFrames: number }
type RenderWitness = {
  clockId: string; sampleRate: number; triggerFrames: number[]; truncated: boolean
  windows: Array<{ startFrame: number; pcm16: string } & Partial<WitnessClock>>
  recorderWarmup?: { observedBlocks: number; lastWarmupFrame: number }
}

const EMPTY_METRICS: HarnessMetrics = {
  pcmBytesSent: 0,
  wsOpen: false,
  audioContextState: "unknown",
  sessionTurnRequested: false,
  lastError: "",
  sessionReady: false,
  audioFramesReceived: 0,
  turnCompleteMessages: 0,
  interruptedReply: -1,
  latestAudioReply: -1,
  staleAudioFrames: 0,
}

type HarnessConfig = { transport: HarnessTransport; wsBase: string; nativePlayback: boolean }

function readTransport(): HarnessConfig {
  const params = new URLSearchParams(window.location.search)
  const transport = params.get("transport") === "pipecat" ? "pipecat" : "http"
  return { transport, wsBase: params.get("ws") || "http://127.0.0.1:8799",
    nativePlayback: transport === "pipecat" && params.get("playback") === "native" }
}

export function VoiceDuplexHarness() {
  const [metrics, setMetrics] = useState<HarnessMetrics>(EMPTY_METRICS)
  const acceptanceContextRef = useRef<AudioContext | null>(null)
  const restoreAcceptanceResumeRef = useRef<(() => void) | null>(null)
  const acousticCaptureRef = useRef<ReturnType<typeof createAcousticAcceptanceCapture> | null>(null)
  const renderedAudibleBlocksRef = useRef(0)
  const captureBusRef = useRef<GainNode | null>(null)
  const witnessRef = useRef<{
    node: AudioWorkletNode; bus: GainNode; data: RenderWitness; inlineTap?: AudioNode;
  } | null>(null)
  const detachWitness = () => {
    const w = witnessRef.current
    if (!w) return
    witnessRef.current = null
    w.node.port.onmessage = null
    w.bus.disconnect(w.node)
    w.node.disconnect()
    w.node.port.close()
    if (w.inlineTap) w.bus.connect(w.inlineTap)
  }
  const diagnosticPeerRef = useRef<RTCPeerConnection | null>(null)
  const nativeActivationRef = useRef<HTMLAudioElement | null>(null)
  const nativeActivationState = useRef<"absent" | "pending" | "playing" | "blocked">("absent")
  const nativeStreamRef = useRef<MediaStream | null>(null)
  const releaseNativeActivation = () => {
    const audio = nativeActivationRef.current
    nativeActivationRef.current = null
    nativeActivationState.current = "absent"
    if (!audio) return
    audio.pause()
    audio.srcObject = null
    audio.remove()
  }
  const nativeSourceRef = useRef<MediaStreamAudioSourceNode | null>(null)
  const attachNativePlayback = () => {
    const ctx = acceptanceContextRef.current
    const stream = nativeStreamRef.current
    const capture = acousticCaptureRef.current
    if (!ctx || !stream || !capture) return
    nativeSourceRef.current?.disconnect()
    const source = ctx.createMediaStreamSource(stream)
    source.connect(ctx.destination)
    if (captureBusRef.current) source.connect(captureBusRef.current)
    nativeSourceRef.current = source
  }
  const [recording, setRecording] = useState(false)
  const [captureStarting, setCaptureStarting] = useState(false)
  const captureStartingRef = useRef(false)
  const [captureError, setCaptureError] = useState("")
  const [captureArtifacts, setCaptureArtifacts] = useState<{ audioUrl: string; manifestUrl: string; audioFilename: string } | null>(null)
  const [config, setConfig] = useState<HarnessConfig | null>(null)
  const [harnessReady, setHarnessReady] = useState(false)
  const [turn, setTurn] = useState<{ assistantText: string; userText: string; conversationId: string }>({
    assistantText: "",
    userText: "",
    conversationId: "",
  })

  useEffect(() => {
    setConfig(readTransport())
  }, [])

  // Installs the browser mocks. No "already patched" guard: React StrictMode in
  // dev mounts, cleans up, then mounts again, and the cleanup restores every
  // native API. The second run has to install the mocks again, or the page is
  // left unpatched and never reports ready.
  useEffect(() => {
    if (!config || typeof window === "undefined") return
    const { transport, wsBase, nativePlayback } = config
    const params = new URLSearchParams(window.location.search)
    const referenceId = params.get("frameWitness") === "1" ? params.get("replyReference") : null
    const nativePeers = new Set<RTCPeerConnection>()

    const pcm = {
      bytes: 0,
      open: false,
      sessionTurn: false,
      sessionReady: false,
      audioFrames: 0,
      turnComplete: 0,
      interruptedReply: -1,
      latestAudioReply: -1,
      staleAudioFrames: 0,
    }
    const NativeWebSocket = window.WebSocket
    const origFetch = window.fetch
    const OrigAudioContext = window.AudioContext
    const origGUM = navigator.mediaDevices.getUserMedia
    const prevHarnessFlag = window.__GRAVITRE_VOICE_DUPLEX_HARNESS
    const prevOrg = window.localStorage.getItem(ORG_STORAGE_KEY)

    if (transport === "http") {
      window.WebSocket = class MockDeepgramWS {
        static CONNECTING = 0
        static OPEN = 1
        static CLOSING = 2
        static CLOSED = 3
        readyState = 1
        binaryType = "arraybuffer"
        onopen: ((ev: Event) => void) | null = null
        onmessage: ((ev: MessageEvent) => void) | null = null
        onerror: ((ev: Event) => void) | null = null
        onclose: ((ev: CloseEvent) => void) | null = null

        constructor(_url: string | URL, _protocols?: string | string[]) {
          pcm.open = true
          queueMicrotask(() => {
            this.onopen?.(new Event("open"))
            setTimeout(() => {
              const payload = JSON.stringify({
                type: "Results",
                is_final: true,
                speech_final: true,
                channel: { alternatives: [{ transcript: "hello harness", confidence: 0.99 }] },
              })
              this.onmessage?.({ data: payload } as MessageEvent)
            }, 120)
          })
        }

        send(data: ArrayBuffer | ArrayBufferView | Blob | string) {
          if (typeof data === "string") return
          if (data instanceof ArrayBuffer) {
            pcm.bytes += data.byteLength
          } else if (ArrayBuffer.isView(data)) {
            pcm.bytes += data.byteLength
          }
        }

        close() {
          pcm.open = false
          this.readyState = 3
        }
      } as unknown as typeof WebSocket
    } else {
      // Real socket to the Pipecat harness server, instrumented so the test can
      // see both directions of the production JSON/PCM protocol.
      class InstrumentedPipecatWS extends NativeWebSocket {
        private nativeReady = !nativePlayback
        constructor(url: string | URL, protocols?: string | string[]) {
          const target = new URL(url, window.location.href)
          if (nativePlayback) target.searchParams.set("playback", "native")
          if (referenceId && /^[a-f0-9]{32}$/.test(referenceId)) target.searchParams.set("reply_reference", referenceId)
          super(target, protocols)
          if (nativePlayback) this.setupNative()

          this.addEventListener("open", () => {
            pcm.open = true
          })
          this.addEventListener("close", () => {
            pcm.open = false
          })
          this.addEventListener("message", (ev: MessageEvent) => {
            try {
              const msg = JSON.parse(String(ev.data)) as { type?: string; reply_id?: number }
              if (msg.type === "session.ready") pcm.sessionReady = true
              if (msg.type === "speech.interrupted" && typeof msg.reply_id === "number") pcm.interruptedReply = Math.max(pcm.interruptedReply, msg.reply_id)
              if (msg.type === "audio") {
                pcm.audioFrames += 1
                if (typeof msg.reply_id === "number") {
                  pcm.latestAudioReply = Math.max(pcm.latestAudioReply, msg.reply_id)
                  if (msg.reply_id <= pcm.interruptedReply) pcm.staleAudioFrames += 1
                } else if (pcm.interruptedReply >= 0) pcm.staleAudioFrames += 1
              }
              if (msg.type === "assistant_turn.complete") pcm.turnComplete += 1
            } catch {
              /* non-JSON frames are not part of this protocol */
            }
          })
        }

        private setupNative() {
          const peer = new RTCPeerConnection({ iceServers: [] })
          nativePeers.add(peer)
          if (referenceId) diagnosticPeerRef.current = peer
          const fail = (error: unknown) => {
            setMetrics(prev => ({ ...prev, lastError: String(error) }))
            peer.close()
            this.close()
          }
          peer.addTransceiver("audio", { direction: "recvonly" })
          peer.ontrack = ({ track }) => {
            const stream = new MediaStream([track])
            nativeStreamRef.current = stream
            releaseNativeActivation()
            // Isolated experiment only. Keep Web Audio as the sole audible
            // route: the media element activates the receiver but stays muted.
            if (params.get("nativeActivation") === "muted-element") {
              const audio = document.createElement("audio")
              audio.muted = true
              audio.defaultMuted = true
              audio.hidden = true
              audio.srcObject = stream
              document.body.append(audio)
              nativeActivationRef.current = audio
              nativeActivationState.current = "pending"
              void audio.play().then(
                () => { if (nativeActivationRef.current === audio) nativeActivationState.current = "playing" },
                () => { if (nativeActivationRef.current === audio) nativeActivationState.current = "blocked" },
              )
            }
            attachNativePlayback()
          }
          const onMessage = (event: MessageEvent) => {
            try {
              const answer = JSON.parse(String(event.data))
              if (answer.type !== "native.answer") return
              this.removeEventListener("message", onMessage)
              void peer.setRemoteDescription({ type: "answer", sdp: answer.sdp })
                .then(() => { this.nativeReady = true }).catch(fail)
            } catch (error) { fail(error) }
          }
          this.addEventListener("message", onMessage)
          this.addEventListener("close", () => {
            peer.close()
            nativePeers.delete(peer)
            releaseNativeActivation()
            if (diagnosticPeerRef.current === peer) diagnosticPeerRef.current = null
            nativeSourceRef.current?.disconnect()
            nativeSourceRef.current = null
            nativeStreamRef.current = null
          }, { once: true })
          this.addEventListener("open", () => {
            void (async () => {
              await peer.setLocalDescription(await peer.createOffer())
              if (peer.iceGatheringState !== "complete") {
                await new Promise<void>((resolve, reject) => {
                  const done = () => {
                    if (peer.iceGatheringState !== "complete") return
                    window.clearTimeout(timer)
                    peer.removeEventListener("icegatheringstatechange", done)
                    resolve()
                  }
                  const timer = window.setTimeout(() => {
                    peer.removeEventListener("icegatheringstatechange", done)
                    reject(new Error("Native ICE gathering timed out"))
                  }, 5000)
                  peer.addEventListener("icegatheringstatechange", done)
                  done()
                })
              }
              super.send(JSON.stringify({ type: "native.offer", sdp: peer.localDescription?.sdp }))
            })().catch(fail)
          }, { once: true })
        }

        send(data: string | ArrayBufferLike | Blob | ArrayBufferView) {
          if (!this.nativeReady) return
          if (typeof data === "string") {
            try {
              const msg = JSON.parse(data) as { type?: string; pcm16_b64?: string }
              if (msg.type === "audio" && typeof msg.pcm16_b64 === "string") {
                pcm.bytes += Math.floor((msg.pcm16_b64.length * 3) / 4)
              }
            } catch {
              /* ignore */
            }
          }
          super.send(data)
        }
      }
      window.WebSocket = InstrumentedPipecatWS as unknown as typeof WebSocket
      window.__GRAVITRE_VOICE_DUPLEX_HARNESS = true
      window.localStorage.setItem(
        ORG_STORAGE_KEY,
        JSON.stringify({ id: "00000000-0000-4000-8000-0000000000a1", name: "Voice Harness Org" }),
      )
    }

    // apiFetch calls global fetch. Install the mock before the user can click
    // Start so no request escapes to the /api proxy/backend during this guard.
    window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(typeof input === "string" ? input : input instanceof URL ? input : input.url)
      if (transport === "pipecat") {
        if (url.includes("/api/voice/status")) {
          return new Response(
            JSON.stringify({
              stt_enabled: true,
              tts_enabled: true,
              pipecat_enabled: true,
              pipecat_available: true,
              pipecat_ws_clients_accepted: true,
              pipecat_ws_hint: wsBase,
              pipecat_ws_path: "/api/voice/pipecat/ws",
            }),
            { status: 200, headers: { "content-type": "application/json" } },
          )
        }
        return origFetch(input, init)
      }
      if (url.includes("/api/voice/stt/live-token") || url.includes("/api/voice/stt/token")) {
        return new Response(
          JSON.stringify({
            ws_url: "wss://api.deepgram.com/v1/listen?model=nova-2",
            access_token: "harness-token",
            authorization: "Bearer harness-token",
            expires_in_seconds: 60,
            encoding: "linear16",
            sample_rate: 16000,
            provider: "deepgram",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        )
      }
      if (url.includes("/api/voice/session/turn")) {
        pcm.sessionTurn = true
        const body = '{"type":"voice.turn.complete","text":"Harness heard you.","transcript":"Harness heard you."}\n'
        return new Response(body, {
          status: 200,
          headers: { "content-type": "application/x-ndjson" },
        })
      }
      if (url.includes("/api/voice/turn-taking/event")) {
        return new Response(
          JSON.stringify({
            state: {},
            finalized_transcript: "hello harness",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        )
      }
      return origFetch(input, init)
    }

    // `state` lives on BaseAudioContext.prototype, so walk the chain for it.
    let nativeStateGetter: (() => AudioContextState) | undefined
    for (let proto: object | null = OrigAudioContext.prototype; proto; proto = Object.getPrototypeOf(proto)) {
      const descriptor = Object.getOwnPropertyDescriptor(proto, "state")
      if (descriptor?.get) {
        nativeStateGetter = descriptor.get as () => AudioContextState
        break
      }
    }

    const capture: { ctx: AudioContext | null } = { ctx: null }

    /**
     * Reproduces Chrome's autoplay policy: a freshly constructed AudioContext is
     * suspended. A capture graph that never calls resume() therefore starves its
     * ScriptProcessor and streams zero PCM — the exact regression under guard.
     * Without this, the harness click counts as a user gesture, the context
     * starts "running", and the bug cannot reproduce.
     */
    class AutoplayBlockedAudioContext extends OrigAudioContext {
      private blocked = true
      private readonly suspended: Promise<void>

      constructor(options?: AudioContextOptions) {
        super(options)
        this.suspended = OrigAudioContext.prototype.suspend.call(this)
        Object.defineProperty(this, "state", {
          configurable: true,
          get: () => (this.blocked ? "suspended" : (nativeStateGetter?.call(this) ?? "unknown")),
        })
        capture.ctx = this
      }

      async resume(): Promise<void> {
        await this.suspended.catch(() => {})
        this.blocked = false
        return OrigAudioContext.prototype.resume.call(this)
      }
    }

    window.AudioContext = AutoplayBlockedAudioContext as unknown as typeof AudioContext

    if (params.get("speechFixture") !== "1") navigator.mediaDevices.getUserMedia = async () => {
      // Deliberately the unwrapped context: only the hook's capture graph is
      // subject to the autoplay block, so the assertion targets the hook.
      const ctx = new OrigAudioContext()
      const dest = ctx.createMediaStreamDestination()
      const osc = ctx.createOscillator()
      osc.frequency.value = 440
      osc.connect(dest)
      osc.start()
      await ctx.resume().catch(() => {})
      return dest.stream
    }

    setHarnessReady(true)

    const interval = window.setInterval(() => {
      setMetrics((prev) => ({
        pcmBytesSent: pcm.bytes,
        wsOpen: pcm.open,
        audioContextState: capture.ctx
          ? (nativeStateGetter?.call(capture.ctx) ?? "unknown")
          : "absent",
        sessionTurnRequested: pcm.sessionTurn,
        lastError: prev.lastError,
        sessionReady: pcm.sessionReady,
        audioFramesReceived: pcm.audioFrames,
        turnCompleteMessages: pcm.turnComplete,
        interruptedReply: pcm.interruptedReply,
        latestAudioReply: pcm.latestAudioReply,
        staleAudioFrames: pcm.staleAudioFrames,
      }))
    }, 100)

    return () => {
      window.clearInterval(interval)
      for (const peer of nativePeers) peer.close()
      diagnosticPeerRef.current = null
      releaseNativeActivation()
      nativeSourceRef.current?.disconnect()
      nativeSourceRef.current = null
      nativeStreamRef.current = null
      window.fetch = origFetch
      window.WebSocket = NativeWebSocket
      window.AudioContext = OrigAudioContext
      navigator.mediaDevices.getUserMedia = origGUM
      window.__GRAVITRE_VOICE_DUPLEX_HARNESS = prevHarnessFlag
      if (prevOrg === null) window.localStorage.removeItem(ORG_STORAGE_KEY)
      else window.localStorage.setItem(ORG_STORAGE_KEY, prevOrg)
      setHarnessReady(false)
    }
  }, [config])

  const duplex = useVoiceDuplexSession({
    acousticAcceptanceFactory: (ctx) => {
      acceptanceContextRef.current = ctx
      restoreAcceptanceResumeRef.current?.()
      acousticCaptureRef.current?.dispose()
      const capture = createAcousticAcceptanceCapture(ctx)
      acousticCaptureRef.current = capture
      detachWitness()
      captureBusRef.current?.disconnect()
      const bus = ctx.createGain()
      bus.connect(capture.outputTap)
      captureBusRef.current = bus
      attachNativePlayback()
      return { acceptanceOutputTap: bus, onAcousticTiming: capture.onAcousticTiming }
    },
    forceHttpDuplex: config?.transport !== "pipecat",
    enabled: true,
    onError: (message) => {
      console.error("[voice-duplex-harness]", message)
      setMetrics((prev) => ({ ...prev, lastError: message }))
    },
    onConversationId: (id) => setTurn((prev) => ({ ...prev, conversationId: id })),
    onTurnComplete: (result) =>
      setTurn((prev) => ({
        assistantText: result.assistantText,
        userText: result.userText,
        conversationId: result.conversationId || prev.conversationId,
      })),
  })

  // Capture is only enabled by an explicit click on this gated /e2e page.
  // Keep binary audio local to the browser; links are object URLs, not uploads.
  const startAcousticCapture = async () => {
    if (captureStartingRef.current || recording) return
    captureStartingRef.current = true
    setCaptureStarting(true)
    try {
      if (!acousticCaptureRef.current) throw new Error("Start the Pipecat voice harness first")
      const activeCapture = acousticCaptureRef.current
      const params = new URLSearchParams(window.location.search)
      const witnessMode = params.get("frameWitness")
      const warmRecorder = witnessMode === "joined-inline" && params.get("joinedRecorderWarmup") === "1"
      if (witnessMode === "1" || witnessMode === "joined-inline") {
        const ctx = acceptanceContextRef.current
        const bus = captureBusRef.current
        if (!ctx || !bus || !ctx.audioWorklet) throw new Error("Render witness unavailable")
        const processorName = "gravitre-acceptance-witness-" + crypto.randomUUID()
        const url = URL.createObjectURL(new Blob([WITNESS_MODULE.replace("gravitre-acceptance-witness", processorName)], { type: "text/javascript" }))
        try { await ctx.audioWorklet.addModule(url) } finally { URL.revokeObjectURL(url) }
        if (captureBusRef.current !== bus) throw new Error("Capture context changed")
        const inline = witnessMode === "joined-inline"
        const inlineTap = inline ? activeCapture.outputTap : undefined
        const node = new AudioWorkletNode(ctx, processorName, {
          channelCount: 1, channelCountMode: "explicit", outputChannelCount: [1],
          processorOptions: { inline },
        })
        const data: RenderWitness = { clockId: crypto.randomUUID(), sampleRate: ctx.sampleRate,
          triggerFrames: [], windows: [], truncated: false }
        renderedAudibleBlocksRef.current = 0
        witnessRef.current = { node, bus, data, inlineTap }
        node.port.onmessage = ({ data: { startFrame, pcm, ...clock } }: MessageEvent<{ startFrame: number; pcm: Int16Array } & Partial<WitnessClock>>) => {
          if (data.windows.length >= 12000) { data.truncated = true; return }
          if (pcm.some(sample => Math.abs(sample) > 500)) renderedAudibleBlocksRef.current++
          const bytes = new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength)
          data.windows.push({ startFrame, pcm16: btoa(String.fromCharCode(...bytes)), ...(inline ? {
            sequence: clock.sequence, renderTime: clock.renderTime, inputFrames: clock.inputFrames,
          } : {}) })
        }
        if (inlineTap) {
          // The joined proof uses one capture branch: witness and recorder see
          // the same post-duck float stream before recording starts.
          bus.disconnect(inlineTap)
          bus.connect(node)
          node.connect(inlineTap)
        } else {
          bus.connect(node)
          node.connect(ctx.destination) // silent output keeps legacy probes scheduled
        }
        if (warmRecorder) {
          // Delay only recorder startup. The trace retains every worklet
          // window, including warmup silence and any startup discontinuity.
          const deadline = performance.now() + 2500
          while (data.windows.length < 64 && performance.now() < deadline && witnessRef.current?.node === node) {
            await new Promise<void>(resolve => setTimeout(resolve, 8))
          }
          if (witnessRef.current?.node !== node || acceptanceContextRef.current !== ctx
              || acousticCaptureRef.current !== activeCapture || ctx.state !== "running"
              || data.windows.length < 64 || data.truncated || renderedAudibleBlocksRef.current !== 0) {
            throw new Error("Joined recorder warmup did not complete on the same idle audio graph")
          }
          data.recorderWarmup = {
            observedBlocks: data.windows.length, lastWarmupFrame: data.windows.at(-1)!.startFrame,
          }
        }
      }
      activeCapture.start()
      setCaptureError("")
      setRecording(true)
    } catch (error) {
      detachWitness()
      setCaptureError(error instanceof Error ? error.message : "Capture could not start")
    } finally {
      captureStartingRef.current = false
      setCaptureStarting(false)
    }
  }

  const stopAcousticCapture = async () => {
    try {
      if (!acousticCaptureRef.current) throw new Error("No active capture")
      const { audio, manifest } = await acousticCaptureRef.current.stop()
      const audioUrl = URL.createObjectURL(audio)
      const extension = audio.type.includes("mp4") ? "m4a" : audio.type.includes("ogg") ? "ogg" : audio.type.includes("webm") ? "webm" : "bin"
      const audioFilename = `gravitre-post-duck-browser-audio.${extension}`
      const captured = witnessRef.current?.data
      const renderWitness = captured ? { ...captured,
        captureId: new URLSearchParams(window.location.search).get("replyReference"),
        path: config?.nativePlayback ? "native" : "pcm",
        cancelledReplyId: metrics.interruptedReply,
      } : undefined
      detachWitness()
      const manifestUrl = URL.createObjectURL(new Blob([
        JSON.stringify(renderWitness ? { ...manifest, renderWitness } : manifest, null, 2),
      ], { type: "application/json" }))
      setCaptureArtifacts((previous) => {
        if (previous) {
          URL.revokeObjectURL(previous.audioUrl)
          URL.revokeObjectURL(previous.manifestUrl)
        }
        return { audioUrl, manifestUrl, audioFilename }
      })
      setRecording(false)
    } catch (error) {
      setCaptureError(error instanceof Error ? error.message : "Capture could not stop")
    }
  }

  useEffect(() => {
    return () => {
      restoreAcceptanceResumeRef.current?.()
      detachWitness()
      captureBusRef.current?.disconnect()
      acousticCaptureRef.current?.dispose()
    }
  }, [])

  useEffect(() => {
    window.__voiceDuplexHarness = {
      ...metrics,
      suspendOutput: async () => {
        const ctx = acceptanceContextRef.current
        if (!ctx) throw new Error("No acceptance audio context")
        restoreAcceptanceResumeRef.current?.()
        // Simulate a real autoplay restriction while actually suspending
        // Chromium's audio clock. The production statechange handler may
        // attempt resume, but cannot unlock until the test's explicit gesture.
        const descriptor = Object.getOwnPropertyDescriptor(ctx, "resume")
        Object.defineProperty(ctx, "resume", {
          configurable: true,
          value: async () => { throw new DOMException("Acceptance autoplay restriction", "NotAllowedError") },
        })
        restoreAcceptanceResumeRef.current = () => {
          if (descriptor) Object.defineProperty(ctx, "resume", descriptor)
          else Reflect.deleteProperty(ctx, "resume")
          restoreAcceptanceResumeRef.current = null
        }
        await ctx.suspend()
      },
      resumeOutput: async () => {
        restoreAcceptanceResumeRef.current?.()
        await duplex.resumeBlockedPlayback()
      },
      outputState: () => acceptanceContextRef.current?.state ?? "absent",
      renderedAudibleBlocks: () => renderedAudibleBlocksRef.current,
      renderWitnessBlocks: () => witnessRef.current?.data.windows.length ?? 0,
      renderClockFrame: () => {
        const ctx = acceptanceContextRef.current
        if (!ctx || !witnessRef.current || ctx.state !== "running") return null
        return Math.round(ctx.currentTime * ctx.sampleRate)
      },
      matchedPlaybackDiagnostics: async () => {
        const peer = diagnosticPeerRef.current
        const track = nativeStreamRef.current?.getAudioTracks()[0]
        const witness = witnessRef.current?.data
        const out = {
          peerState: peer?.connectionState ?? "absent",
          trackState: track?.readyState ?? "absent",
          trackMuted: track?.muted ?? false,
          sourceAttached: nativeSourceRef.current !== null,
          outputState: acceptanceContextRef.current?.state ?? "absent",
          outputSampleRate: acceptanceContextRef.current?.sampleRate ?? 0,
          renderBlocks: witness?.windows.length ?? 0,
          audibleBlocks: renderedAudibleBlocksRef.current,
          witnessActive: Boolean(witness),
          witnessTruncated: Boolean(witness?.truncated),
          receiverActivation: nativeActivationState.current,
          activationMuted: nativeActivationRef.current?.muted ?? false,
          inboundAudioPackets: 0,
          inboundAudioSamples: 0,
          inboundAudioEnergy: 0,
          inboundJitterEmittedSamples: 0,
          statsAvailable: false,
        }
        if (!peer) return out
        try {
          const reports = await peer.getStats()
          reports.forEach(report => {
            if (report.type !== "inbound-rtp" || (report.kind ?? report.mediaType) !== "audio") return
            if (Number.isSafeInteger(report.packetsReceived)) out.inboundAudioPackets += report.packetsReceived
            if (Number.isSafeInteger(report.totalSamplesReceived)) out.inboundAudioSamples += report.totalSamplesReceived
            if (Number.isFinite(report.totalAudioEnergy)) out.inboundAudioEnergy += report.totalAudioEnergy
            if (Number.isSafeInteger(report.jitterBufferEmittedCount)) out.inboundJitterEmittedSamples += report.jitterBufferEmittedCount
          })
          out.statsAvailable = true
        } catch { /* Disconnect may race with a failed trial. */ }
        return out
      },
      submitFinal: (text: string) => {
        void duplex.submitFinalTranscript(text)
      },
    }
  }, [metrics, duplex])

  return (
    <div
      data-testid="voice-duplex-harness"
      data-ready={harnessReady ? "true" : "false"}
      data-transport={config?.transport ?? ""}
      data-presence={duplex.presence}
      data-active={duplex.isActive ? "true" : "false"}
      data-pcm-bytes={metrics.pcmBytesSent}
      data-ws-open={metrics.wsOpen ? "true" : "false"}
      data-session-turn={metrics.sessionTurnRequested ? "true" : "false"}
      data-session-ready={metrics.sessionReady ? "true" : "false"}
      data-audio-frames={metrics.audioFramesReceived}
      data-turn-complete-messages={metrics.turnCompleteMessages}
      data-interrupted-reply={metrics.interruptedReply}
      data-latest-audio-reply={metrics.latestAudioReply}
      data-stale-audio-frames={metrics.staleAudioFrames}
      data-user-text={turn.userText}
      data-assistant-text={turn.assistantText}
      data-conversation-id={turn.conversationId}
      data-last-error={metrics.lastError}
      data-capture-ctx-state={metrics.audioContextState}
      className="p-6"
    >
      <p className="text-sm">Voice duplex harness — presence: {duplex.presence}</p>
      <p className="mt-2 text-sm">
        Explicit acceptance-only recording of post-duck browser audio.
        No microphone capture, automatic recording, or upload. Use
        transport=pipecat for the real browser playback path and test server.
      </p>
      <div className="mt-3 flex gap-2">
        <button type="button" data-testid="acoustic-capture-start"
          disabled={!harnessReady || captureStarting || recording || !duplex.isActive || !acousticCaptureRef.current}
          onClick={startAcousticCapture} className="rounded-md border px-3 py-2 text-sm">
          Start local audio capture
        </button>
        <button type="button" data-testid="acoustic-capture-stop"
          disabled={!recording} onClick={() => void stopAcousticCapture()}
          className="rounded-md border px-3 py-2 text-sm">
          Stop capture
        </button>
      </div>
      {captureError && <p role="alert" className="mt-2 text-sm">{captureError}</p>}
      {captureArtifacts && (
        <div className="mt-2 flex gap-3 text-sm">
          <a href={captureArtifacts.audioUrl} download={captureArtifacts.audioFilename}>Save audio recording</a>
          <a href={captureArtifacts.manifestUrl} download="gravitre-acoustic-timeline.json">Save timing manifest</a>
        </div>
      )}
      <button type="button" data-testid="voice-duplex-interrupt" disabled={!duplex.isActive}
        onClick={() => {
          const witness = witnessRef.current?.data
          const ctx = acceptanceContextRef.current
          if (witness && ctx) witness.triggerFrames.push(Math.round(ctx.currentTime * ctx.sampleRate))
          void duplex.bargeIn()
        }}>Interrupt reply</button>
      <button
        type="button"
        data-testid="voice-duplex-start"
        disabled={!harnessReady}
        onClick={() => duplex.toggle()}
        className="mt-3 rounded-md border px-3 py-2 text-sm"
      >
        Toggle voice
      </button>
    </div>
  )
}
