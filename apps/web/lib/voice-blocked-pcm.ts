export type BlockedVoicePcm = { pcm: Int16Array; sampleRate: number; replyId: number | null }

/** Unstamped buffered audio cannot be proven newer than an interruption. */
export function retainBlockedPcmAfterCut(
  queue: BlockedVoicePcm[], interruptedThrough: number | null,
): BlockedVoicePcm[] {
  if (interruptedThrough === null) return []
  return queue.filter(({ replyId }) => replyId !== null && replyId > interruptedThrough)
}
