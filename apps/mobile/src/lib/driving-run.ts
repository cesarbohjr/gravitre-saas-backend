import { createAudioSessionController, type AudioSessionBridge, type AudioSessionController, type ResumeResult } from "./audio-session"
import { startDrivingSession, type DrivingSession, type OpenSocket } from "./driving-session"
import type { DrivingMachine } from "./driving-state"
import type { MicCapture, PcmPlayer } from "./pcm"

/*
 * One hands-free drive (FRONT-007 D1): it starts listening on open and needs no taps to talk. It
 * puts together the pieces built behind the gate:
 * - the Driving session over Voice's socket (driving-session.ts, native-socket.ts),
 * - the phone's audio session (audio-session.ts: car/Bluetooth routing, calls, route changes),
 * - the microphone frames and reply playback (pcm.ts).
 *
 * Behind the gate: nothing in the app starts a drive. The caller must already have the driver's
 * consent (DrivingConsent.tsx) and Voice and Core's go-ahead (activation is blocked until approvals
 * can only wait on the server).
 *
 * What it keeps:
 * - the microphone runs only while the drive is listening or answering, and is released on a pause
 *   and at the end, so a phone call never has Gravitre's microphone open;
 * - nothing captured during a pause is sent; resume starts a fresh capture;
 * - mute sends nothing while on, and leaves the microphone running so unmuting needs no new prompt;
 * - when the server ends the drive, or it fails, everything is released as if the driver had ended it;
 * - after the end, nothing restarts: late microphone, player or audio-session callbacks change nothing.
 */

export type DrivingRunOptions = {
  apiBase: string
  token: () => Promise<string | null>
  orgId: string
  conversationId?: string | null
  open: OpenSocket
  audio: AudioSessionBridge
  /** Starts the microphone; null when it isn't available or allowed. */
  startMic: (onFrame: (b64: string) => void) => Promise<MicCapture | null>
  player: (onPlayout: (active: boolean) => void) => PcmPlayer
  onState: (m: DrivingMachine) => void
}

export type DrivingRun = {
  end: () => Promise<void>
  /** The driver's resume after a pause; refused while a call is on or audio can't be held. */
  resume: () => Promise<ResumeResult>
  setMuted: (muted: boolean) => void
  machine: () => DrivingMachine
}

export async function startDrivingRun(o: DrivingRunOptions): Promise<DrivingRun> {
  let mic: MicCapture | null = null
  let muted = false
  let over = false
  let micGen = 0
  let session: DrivingSession | null = null
  let finishing: Promise<void> | null = null
  // Set once the session exists; the session can end during its own start (no token, refused).
  let controller: AudioSessionController | null = null

  const stopMic = () => {
    micGen++
    mic?.stop()
    mic = null
  }

  const player = o.player((active) => { if (!over) session?.playout(active) })

  const finish = (): Promise<void> => {
    finishing ??= (async () => {
      over = true
      stopMic()
      player.close()
      await controller?.end()
    })()
    return finishing
  }

  const listening = (m: DrivingMachine) => m.state === "listening" || m.state === "thinking" || m.state === "speaking"

  const startMic = async () => {
    if (over || mic || !session || !listening(session.machine())) return
    const mine = ++micGen
    const s = session
    const cap = await o.startMic((b64) => { if (!over && !muted && mine === micGen) s.sendAudio(b64) })
    if (mine !== micGen || over || !listening(s.machine())) { cap?.stop(); return }
    if (!cap) { s.nativePause("mic"); return }
    mic = cap
  }

  session = await startDrivingSession({
    apiBase: o.apiBase,
    token: o.token,
    orgId: o.orgId,
    conversationId: o.conversationId ?? null,
    open: o.open,
    onAudio: (a) => { if (!over) player.enqueue({ pcm16b64: a.pcm16b64, sampleRate: a.sampleRate, channels: a.channels }) },
    onFlush: () => player.flush(),
    onState: (m) => {
      if (m.state === "paused") stopMic()
      else if (m.state === "ended") void finish()
      else if (listening(m) && !mic) void startMic()
      o.onState(m)
    },
  })
  const s = session
  const audio = createAudioSessionController(o.audio, s)
  controller = audio

  // Listening (and with it the microphone) starts only once the audio session is held.
  if (s.machine().state === "ended") await finish()
  else await audio.start()

  return {
    async end() {
      if (!over) s.end()
      await finish()
    },
    // A granted resume settles the session back to listening, and that restarts the microphone.
    resume: () => audio.resume(),
    setMuted(m) { muted = m },
    machine: () => s.machine(),
  }
}
