import type { DrivingSession } from "./driving-session"

/*
 * Driving mode's audio session on the phone (FRONT-007 D4, D5): the page side of the native plugin
 * in src-tauri/plugins/audio-session. Behind the gate: nothing in the app imports this file.
 *
 * Voice's contract (FRONT_007_DRIVING_VOICE_CONTRACT.md, "Paused"): a phone call, loss of the audio
 * route or an unavailable microphone is a native interruption that Front owns. Front stops capture and
 * playout, and resumes only after the route and authorization are usable again. The Driving session
 * (driving-session.ts) already flushes playout and stops sending audio when paused; this file decides
 * when to pause and when a resume is allowed.
 *
 * What it keeps:
 * - the session is held only while a drive is listening or answering; a pause or the end releases it,
 *   so a call, the car's audio and other apps get it back;
 * - Driving listens only once the session is held (local-ready comes from a successful activation);
 * - nothing resumes by itself, not even when the system says it may (iOS "shouldResume"); resume is
 *   the driver's choice and is refused while the interruption is still on or the route is gone;
 * - nothing is buffered or resent: audio captured while paused is never sent later, and a turn that
 *   may have reached Gravitre before the pause stays as the session left it;
 * - every drive is a generation: events and late activations from an ended drive change nothing.
 */

export type RouteKind = "car" | "bluetooth" | "wired" | "speaker" | "receiver" | "phone" | "unknown"
export type AudioRoute = { output: RouteKind; input: RouteKind | null }

export type NativeAudioEvent =
  | { type: "interruption"; phase: "began"; cause: "call" | "mic" | "other" }
  | { type: "interruption"; phase: "ended"; shouldResume: boolean }
  | { type: "route"; change: "lost" | "added" | "other"; route: AudioRoute }
  | { type: "reset" }

export type ActivateResult =
  | { ok: true; route: AudioRoute }
  | { ok: false; reason: "mic_denied" | "busy" | "unsupported" | "failed" }

export interface AudioSessionBridge {
  activate(): Promise<ActivateResult>
  deactivate(): Promise<void>
  listen(handler: (e: NativeAudioEvent) => void): Promise<() => void>
}

const KINDS: ReadonlySet<string> = new Set<RouteKind>(["car", "bluetooth", "wired", "speaker", "receiver", "phone", "unknown"])

function readRoute(v: unknown): AudioRoute | null {
  if (!v || typeof v !== "object") return null
  const r = v as Record<string, unknown>
  if (typeof r.output !== "string" || !KINDS.has(r.output)) return null
  const input = r.input === undefined || r.input === null ? null : typeof r.input === "string" && KINDS.has(r.input) ? (r.input as RouteKind) : undefined
  if (input === undefined) return null
  return { output: r.output as RouteKind, input }
}

/** A native event, checked field by field; anything else is ignored. */
export function readNativeEvent(raw: unknown): NativeAudioEvent | null {
  if (!raw || typeof raw !== "object") return null
  const e = raw as Record<string, unknown>
  if (e.type === "interruption") {
    if (e.phase === "began" && (e.cause === "call" || e.cause === "mic" || e.cause === "other")) return { type: "interruption", phase: "began", cause: e.cause }
    if (e.phase === "ended") return { type: "interruption", phase: "ended", shouldResume: e.shouldResume === true }
    return null
  }
  if (e.type === "route" && (e.change === "lost" || e.change === "added" || e.change === "other")) {
    const route = readRoute(e.route)
    return route ? { type: "route", change: e.change, route } : null
  }
  if (e.type === "reset") return { type: "reset" }
  return null
}

const PLUGIN = "gravitre-audio-session"

/** The bridge to the native plugin. Any failure that isn't a known refusal reads as "failed". */
export function tauriAudioSession(): AudioSessionBridge {
  return {
    async activate() {
      try {
        const { invoke } = await import("@tauri-apps/api/core")
        const res = (await invoke<{ route?: unknown }>(`plugin:${PLUGIN}|activate`)) ?? {}
        const route = readRoute(res.route)
        return route ? { ok: true, route } : { ok: true, route: { output: "unknown", input: null } }
      } catch (err) {
        const text = typeof err === "string" ? err : err && typeof err === "object" && "code" in err ? String((err as { code: unknown }).code) : ""
        if (/mic_denied/.test(text)) return { ok: false, reason: "mic_denied" }
        if (/busy/.test(text)) return { ok: false, reason: "busy" }
        if (/not (found|allowed)|unknown|plugin/i.test(text)) return { ok: false, reason: "unsupported" }
        return { ok: false, reason: "failed" }
      }
    },
    async deactivate() {
      try {
        const { invoke } = await import("@tauri-apps/api/core")
        await invoke(`plugin:${PLUGIN}|deactivate`)
      } catch {
        // Nothing to release, or no native side: the drive no longer holds a session either way.
      }
    },
    async listen(handler) {
      try {
        const { addPluginListener } = await import("@tauri-apps/api/core")
        const l = await addPluginListener(PLUGIN, "audio", (raw: unknown) => {
          const e = readNativeEvent(raw)
          if (e) handler(e)
        })
        return () => void l.unregister()
      } catch {
        return () => {}
      }
    },
  }
}

type Target = Pick<DrivingSession, "localReady" | "nativePause" | "nativeResume" | "machine">

export type ResumeResult = { ok: true } | { ok: false; reason: "interrupted" | "not_paused" | "ended" | "mic_denied" | "busy" | "unsupported" | "failed" }

export type AudioSessionController = {
  /** Hold the session and, once held, let Driving listen. */
  start: () => Promise<ActivateResult>
  /** The driver's resume after a native pause. Refused while the interruption is on or the route is unusable. */
  resume: () => Promise<ResumeResult>
  /** End of the drive: release the session and ignore anything that arrives later. */
  end: () => Promise<void>
  route: () => AudioRoute | null
  /** The system's hint after an interruption; shown, never acted on by itself. */
  mayResume: () => boolean
}

export function createAudioSessionController(bridge: AudioSessionBridge, target: Target, opts: { onRoute?: (r: AudioRoute) => void } = {}): AudioSessionController {
  let gen = 0
  let held = false
  let interrupted = false
  let mayResume = false
  let route: AudioRoute | null = null
  let unlisten: (() => void) | null = null

  const release = async () => {
    held = false
    await bridge.deactivate()
  }

  const pause = (reason: "call" | "audio" | "mic") => {
    target.nativePause(reason)
    void release()
  }

  const onEvent = (mine: number) => (e: NativeAudioEvent) => {
    if (mine !== gen || target.machine().state === "ended") return
    switch (e.type) {
      case "interruption":
        if (e.phase === "began") {
          interrupted = true
          mayResume = false
          pause(e.cause === "call" ? "call" : e.cause === "mic" ? "mic" : "audio")
        } else {
          interrupted = false
          mayResume = e.shouldResume
        }
        return
      case "route":
        route = e.route
        opts.onRoute?.(e.route)
        // The car or headset went away mid-drive: never carry on out loud on the phone by surprise.
        if (e.change === "lost" && held) pause("audio")
        return
      case "reset":
        held = false
        if (target.machine().state !== "paused") target.nativePause("audio")
        return
    }
  }

  const activate = async (mine: number): Promise<ActivateResult> => {
    const r = await bridge.activate()
    if (mine !== gen || target.machine().state === "ended") {
      // The drive ended while the system was answering: give back what it just granted.
      if (r.ok) await bridge.deactivate()
      return { ok: false, reason: "failed" }
    }
    if (!r.ok) return r
    held = true
    route = r.route
    return r
  }

  return {
    async start() {
      const mine = ++gen
      interrupted = false
      mayResume = false
      unlisten?.()
      const off = await bridge.listen(onEvent(mine))
      if (mine !== gen) { off(); return { ok: false, reason: "failed" } }
      unlisten = off
      const r = await activate(mine)
      if (mine !== gen) return r
      if (r.ok) target.localReady()
      else target.nativePause(r.reason === "mic_denied" ? "mic" : "audio")
      return r
    },
    async resume() {
      const m = target.machine()
      if (m.state === "ended") return { ok: false, reason: "ended" }
      if (m.state !== "paused") return { ok: false, reason: "not_paused" }
      if (interrupted) return { ok: false, reason: "interrupted" }
      const mine = gen
      const r = await activate(mine)
      if (!r.ok) return { ok: false, reason: r.reason }
      mayResume = false
      target.nativeResume()
      return { ok: true }
    },
    async end() {
      gen++
      unlisten?.()
      unlisten = null
      interrupted = false
      mayResume = false
      await release()
    },
    route: () => route,
    mayResume: () => mayResume,
  }
}
