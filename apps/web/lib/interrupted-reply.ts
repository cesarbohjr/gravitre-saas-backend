/**
 * A reply that was cut off (the person spoke over it, stopped it, or the voice session ended mid-turn)
 * is not a finished answer. The transcript marks it so it isn't read as a complete reply.
 */
export const INTERRUPTED_REPLY_NOTE = "Interrupted. This reply was cut off before it finished."

export function isInterruptedReply(message: { role?: string; metadata?: unknown } | null | undefined): boolean {
  if (!message || message.role !== "assistant") return false
  const meta = message.metadata
  return Boolean(meta && typeof meta === "object" && (meta as Record<string, unknown>).cancelled === true)
}
