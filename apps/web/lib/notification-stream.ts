import { notificationsApi } from "@/lib/api"
import { apiFetch } from "@/lib/fetcher"

/** The server says something every 25 seconds, so a connection this quiet is dead. */
const QUIET_MS = 60_000

/**
 * Calls `onChange` when the person's notifications change, on this device or another. It carries no
 * content: the caller reads the saved list again. Listens only while the page is showing, and calls
 * `onChange` after reconnecting, because something may have changed in between.
 */
export function listenForNotifications(onChange: () => void): () => void {
  let connection: AbortController | null = null
  let retry: ReturnType<typeof setTimeout> | undefined
  let soon: ReturnType<typeof setTimeout> | undefined
  let failures = 0
  let connectedBefore = false

  // Several changes at once are one read.
  const changed = () => {
    soon ??= setTimeout(() => { soon = undefined; onChange() }, 200)
  }

  async function connect() {
    if (connection || document.visibilityState === "hidden") return
    const mine = (connection = new AbortController())
    let quiet: ReturnType<typeof setTimeout> | undefined
    const heard = () => {
      clearTimeout(quiet)
      quiet = setTimeout(() => mine.abort(), QUIET_MS)
    }
    try {
      heard()
      const res = await apiFetch(notificationsApi.streamUrl(), { signal: mine.signal, headers: { accept: "text/event-stream" } })
      if (res.status === 403) return // No longer a member: don't keep asking.
      if (res.ok && res.body) {
        const reader = res.body.getReader()
        const decoder = new TextDecoder()
        let rest = ""
        for (;;) {
          const { done, value } = await reader.read()
          if (done || connection !== mine) break
          heard()
          const lines = (rest + decoder.decode(value, { stream: true })).split("\n")
          rest = lines.pop() ?? ""
          for (const line of lines) {
            if (line === "event: connected") {
              failures = 0
              if (connectedBefore) changed()
              connectedBefore = true
            } else if (line === "event: notification") changed()
          }
        }
      }
    } catch (error) {
      // Signed out. Anything else is a broken connection, which only makes news later: the list is also read every minute.
      if ((error as { status?: number } | null)?.status === 401) return
    } finally {
      clearTimeout(quiet)
    }
    if (connection !== mine) return
    connection = null
    // Spread out, so that a restarted server doesn't get everyone in the same second.
    retry = setTimeout(connect, Math.min(60_000, 1_000 * 2 ** failures++) * (0.5 + Math.random()))
  }

  function stop() {
    clearTimeout(retry)
    const last = connection
    connection = null
    last?.abort()
  }
  const showingChanged = () => (document.visibilityState === "hidden" ? stop() : void connect())

  document.addEventListener("visibilitychange", showingChanged)
  void connect()
  return () => {
    document.removeEventListener("visibilitychange", showingChanged)
    clearTimeout(soon)
    stop()
  }
}
