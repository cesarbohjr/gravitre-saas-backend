export const APPROVAL_UNDO_MS = 4000

/** Desktop-only delay; Core still owns whether approval is accepted. */
export function createApprovalWindow(
  later = (fn: () => void, ms: number) => globalThis.setTimeout(fn, ms),
  clear = (timer: ReturnType<typeof setTimeout>) => globalThis.clearTimeout(timer),
) {
  const pending = new Map<string, { timer: ReturnType<typeof setTimeout> | null }>()
  return {
    schedule(id: string, run: () => Promise<void> | void): (() => boolean) | null {
      if (pending.has(id)) return null
      const entry: { timer: ReturnType<typeof setTimeout> | null } = { timer: null }
      const timer = later(async () => {
        if (pending.get(id) !== entry) return
        entry.timer = null
        try { await run() } finally {
          if (pending.get(id) === entry) pending.delete(id)
        }
      }, APPROVAL_UNDO_MS)
      entry.timer = timer
      pending.set(id, entry)
      return () => {
        if (pending.get(id) !== entry || entry.timer === null) return false
        pending.delete(id)
        clear(entry.timer)
        return true
      }
    },
    cancelAll() {
      for (const { timer } of pending.values()) if (timer !== null) clear(timer)
      pending.clear()
    },
  }
}
