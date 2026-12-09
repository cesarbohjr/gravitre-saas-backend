/**
 * Where a finished voice turn may be shown. A live voice turn runs in the conversation it
 * started in; if the person has since opened another conversation, the reply must not be
 * written into the thread on screen.
 */
export function voiceTurnBelongsToActiveConversation(
  turnConversationId: string | null | undefined,
  activeConversationId: string | null | undefined,
): boolean {
  if (!turnConversationId || !activeConversationId) return true
  return turnConversationId === activeConversationId
}
