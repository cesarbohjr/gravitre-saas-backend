/** A first-render timing can only be attributed if that turn starts an idle worklet. */
export function createVoiceRenderReceipt() {
  let pending: { receivedAt: number; queuedAt: number; epoch: number } | null = null
  let consumed = false
  return {
    arm(receivedAt: number, queuedAt: number, epoch: number) {
      if (consumed || pending || !Number.isFinite(receivedAt) || !Number.isFinite(queuedAt)) return
      pending = { receivedAt, queuedAt, epoch }
    },
    complete(epoch: number, renderedAt: number, currentCtxTime: number, now: number): number | null {
      if (!pending || pending.epoch !== epoch ||
          ![renderedAt, currentCtxTime, now].every(Number.isFinite) ||
          renderedAt < pending.queuedAt || renderedAt > currentCtxTime) return null
      const duration = now - pending.receivedAt - (currentCtxTime - renderedAt) * 1000
      pending = null
      consumed = true
      return duration >= 0 && duration < 60_000 ? duration : null
    },
    invalidate() {
      pending = null
      consumed = true
    },
    reset() {
      pending = null
      consumed = false
    },
  }
}
