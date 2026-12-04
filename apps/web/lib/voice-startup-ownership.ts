/** A concurrently started Voice resource remains attempt-owned until claimed. */
export function ownVoiceStartupResource<T>(pending: Promise<T>, dispose: (resource: T) => void) {
  let state: "pending" | "claimed" | "abandoned" = "pending"
  let release: (() => void) | undefined
  const discard = (resource: T) => {
    try { dispose(resource) } catch { /* cleanup must not terminate the newer session */ }
  }
  // Attach the rejection handler immediately. Mic permission can fail or remain
  // pending while the independent worklet load resolves or rejects.
  const observed = pending.then(resource => {
    if (state === "abandoned") discard(resource)
    else release = () => discard(resource)
    return { ok: true as const, resource }
  }, error => ({ ok: false as const, error }))

  function abandon() {
    if (state !== "pending") return
    state = "abandoned"
    release?.()
    release = undefined
  }

  return {
    async claim(stillOwnsAttempt: () => boolean): Promise<T | null> {
      const result = await observed
      if (state !== "pending") return null
      if (!stillOwnsAttempt()) {
        abandon()
        return null
      }
      if (!result.ok) {
        abandon()
        throw result.error
      }
      state = "claimed"
      release = undefined
      return result.resource
    },
    abandon,
  }
}

/** Do not publish an obsolete permission result to shared session state. */
export function admitVoiceMicrophone<T extends { getTracks(): Array<{ stop(): void }> }>(
  stream: T, stillOwnsAttempt: () => boolean,
): T | null {
  if (stillOwnsAttempt()) return stream
  for (const track of stream.getTracks()) track.stop()
  return null
}

/** A failed scheduling attempt already retained its item; leave its suffix in FIFO order. */
export function replayVoiceQueue<T>(queue: T[], schedule: (chunk: T) => boolean): boolean {
  const pending = queue.splice(0)
  for (const [index, chunk] of pending.entries()) {
    if (schedule(chunk)) continue
    queue.push(...pending.slice(index + 1))
    return false
  }
  return true
}
