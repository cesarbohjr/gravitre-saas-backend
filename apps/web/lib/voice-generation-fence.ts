/** Connection-scoped generation validation shared by browser PCM players. */
export function createPlaybackGenerationFence() {
  let highest = -1
  let cancelled = -1
  const allows = (replyId?: number) =>
    replyId === undefined
      ? highest < 0 && cancelled < 0
      : Number.isSafeInteger(replyId) && replyId >= 0 && replyId >= highest && replyId > cancelled
  return {
    allows,
    accept(replyId?: number) {
      if (!allows(replyId)) return false
      if (replyId !== undefined) highest = replyId
      return true
    },
    flush() {
      cancelled = Math.max(cancelled, highest)
      return cancelled
    },
  }
}

/** A server may negotiate once; later readiness cannot change the protocol. */
export function createAudioGenerationNegotiation() {
  let mode: "pending" | "strict" | "legacy" | "fault" = "pending"
  return {
    ready(strict: unknown) {
      const next = strict === true ? "strict" : "legacy"
      if (mode === "pending") mode = next
      else if (mode !== next) mode = "fault"
      return mode
    },
    mode: () => mode,
    acceptsAudio: () => mode === "strict" || mode === "legacy",
  }
}

/** Async recovery is valid only for the exact originating connection. */
export function capturePlaybackRecovery<T, C>(
  read: () => { socket: T; context: C; epoch: number },
) {
  const initial = read()
  return () => {
    const current = read()
    return initial.socket === current.socket && initial.context === current.context && initial.epoch === current.epoch
  }
}

/** A delayed interruption for old output must not flush or reconcile the current reply. */
export function classifyVoiceInterruption(
  strict: boolean, replyId: unknown, highestAudioReply: number,
): "apply" | "stale" | "invalid" {
  if (!strict) return "apply"
  if (typeof replyId !== "number" || !Number.isSafeInteger(replyId) || replyId < 0) return "invalid"
  return replyId < highestAudioReply ? "stale" : "apply"
}
