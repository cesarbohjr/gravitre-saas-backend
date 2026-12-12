import type { DrivingSocket, OpenSocket, SocketHandlers } from "./driving-session"
import { BUILD_PROFILE } from "./profile"

/*
 * Driving mode's transport to Voice on the phone (FRONT-007 D1): the native socket in
 * src-tauri/src/voice_socket.rs, which sends the bearer token in the Authorization header that the
 * contract asks for. A web view's WebSocket can't set that header, and a token in the URL could end
 * up in logs. Behind the gate: nothing in the app imports this file.
 *
 * It fits driving-session.ts's `OpenSocket`. The native open is asynchronous: text sent before the
 * socket is open waits, in order, and is sent once it opens. A close before then closes it as soon
 * as it opens, and nothing waiting is sent. If the open fails, the session hears a 1006 close.
 *
 * The token crosses to the native side only for this build's own Voice origin: wss on the host of
 * the build profile's API (production's API, or the QA build's QA API). Anything else closes with
 * 1008 and nothing is handed over. The native side checks again against the app's identity.
 */

type NativeEvent = { kind: "open" } | { kind: "message"; text: string } | { kind: "close"; code: number; reason: string }

export type NativeBridge = {
  invoke: <T>(cmd: string, args: Record<string, unknown>) => Promise<T>
  /** A Tauri Channel: the native side calls `onmessage` with each event. */
  channel: () => { onmessage: ((e: NativeEvent) => void) | null }
}

async function tauriBridge(): Promise<NativeBridge> {
  const { invoke, Channel } = await import("@tauri-apps/api/core")
  return { invoke, channel: () => new Channel<NativeEvent>() as unknown as { onmessage: ((e: NativeEvent) => void) | null } }
}

/** Only a bearer token goes to the native side; any other header is refused, not dropped silently. */
function tokenFrom(headers: Record<string, string>): string | null {
  const keys = Object.keys(headers)
  if (keys.length !== 1 || keys[0].toLowerCase() !== "authorization") return null
  const m = /^Bearer (\S+)$/.exec(headers[keys[0]])
  return m ? m[1] : null
}

const PROFILE_API = "error" in BUILD_PROFILE ? null : BUILD_PROFILE.apiBase

/** Whether a socket URL is wss on exactly the approved API's host (`host` includes any port). */
export function isApprovedVoiceUrl(url: string, apiBase: string | null): boolean {
  if (!apiBase) return false
  try {
    const u = new URL(url)
    const api = new URL(apiBase)
    return u.protocol === "wss:" && api.protocol === "https:" && u.host === api.host
  } catch {
    return false
  }
}

export function nativeOpenSocket(bridge?: NativeBridge, apiBase: string | null = PROFILE_API): OpenSocket {
  return (url: string, headers: Record<string, string>, h: SocketHandlers): DrivingSocket => {
    let closed = false
    let heardClose = false
    const waiting: string[] = []
    let sendNow: ((text: string) => void) | null = null
    let closeNow: ((code: number) => void) | null = null
    const hearClose = (code: number, reason: string) => {
      if (heardClose) return
      heardClose = true
      h.onClose(code, reason)
    }
    const token = tokenFrom(headers)

    void (async () => {
      if (!token || !isApprovedVoiceUrl(url, apiBase)) { hearClose(1008, ""); return }
      const b = bridge ?? (await tauriBridge().catch(() => null))
      if (!b) { hearClose(1006, ""); return }
      const ch = b.channel()
      ch.onmessage = (e) => {
        if (e.kind === "message") { if (!closed && !heardClose) h.onMessage(e.text) }
        else if (e.kind === "close") hearClose(e.code, e.reason)
      }
      let opened: number
      try {
        opened = await b.invoke<number>("voice_socket_open", { url, token, onEvent: ch })
      } catch {
        hearClose(1006, "")
        return
      }
      if (closed) { void b.invoke("voice_socket_close", { id: opened, code: 1000 }).catch(() => {}); return }
      for (const text of waiting.splice(0)) void b.invoke("voice_socket_send", { id: opened, text }).catch(() => {})
      sendNow = (text) => { void b.invoke("voice_socket_send", { id: opened, text }).catch(() => {}) }
      closeNow = (code) => { void b.invoke("voice_socket_close", { id: opened, code }).catch(() => {}) }
    })()

    return {
      send(text) {
        if (closed || heardClose) return
        if (sendNow) sendNow(text)
        else waiting.push(text)
      },
      close(code) {
        if (closed) return
        closed = true
        closeNow?.(code)
      },
    }
  }
}
