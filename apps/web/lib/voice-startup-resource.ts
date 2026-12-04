/** Keep a parallel startup allocation disposable until the session takes ownership. */
export function ownVoiceStartupResource<T extends { dispose: () => void }>(allocation: Promise<T>) {
  let canceled = false
  let claimed = false
  let acquired: T | null = null
  const dispose = () => {
    const resource = acquired
    acquired = null
    try { resource?.dispose() } catch { /* startup cancellation is best effort */ }
  }
  const ready = allocation.then((resource) => {
    acquired = resource
    if (canceled) dispose()
  })
  // A parallel allocation can fail while the user is still on a permission
  // prompt. Avoid an unhandled rejection without hiding it from the owner.
  void ready.catch(() => undefined)
  return {
    cancel() {
      if (claimed || canceled) return
      canceled = true
      dispose()
    },
    async take(): Promise<T | null> {
      try { await ready } catch (error) {
        if (canceled) return null
        throw error
      }
      if (canceled || claimed || acquired === null) return null
      claimed = true
      const resource = acquired
      acquired = null
      return resource
    },
  }
}
