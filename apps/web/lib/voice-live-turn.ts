import { createVoiceLive } from "@/lib/voice-live-sound"

/**
 * The turn Voice is answering now: what the person said or typed, and the answer so far. It moves to the conversation when the
 * turn ends. Kept outside the page's state, so that only the two lines showing it are drawn again as it grows.
 */
export type LiveVoiceTurn = { conversationId: string | null; said: string; answer: string }

export const liveVoiceTurn = createVoiceLive<LiveVoiceTurn | null>(null)

const same = (text: string) => text.trim().toLowerCase().replace(/\s+/g, " ")

/**
 * Which question a finished answer belongs to. Another one can arrive while the first is being answered: the server then says
 * which it finished, and what has streamed since is no longer all that answer, so its own copy of the text is used.
 * Null when this answer has already been shown.
 */
export function pairAnswer(turn: { asked: string; last: string; streamed: string; full: string; shown: boolean }) {
  const earlier = Boolean(turn.asked && turn.last) && !same(turn.asked).includes(same(turn.last))
  if (turn.shown && !earlier) return null
  return {
    earlier,
    said: turn.asked || turn.last,
    answer: earlier ? turn.full || turn.streamed : turn.streamed || turn.full,
  }
}

/** What the person has chosen for Chat that an open Voice session doesn't know about. Any of it, and Chat answers what they type. */
export function chatOnlyChoice(chosen: {
  mode: string
  department: string
  responseStyle: string
  defaultStyle: string
  selected: unknown
  scopedAgent: boolean
}): boolean {
  // An agent's own chat always uses that agent's style and tools, in Voice too.
  const ownStyle = !chosen.scopedAgent && (chosen.mode !== "fast" || chosen.responseStyle !== chosen.defaultStyle)
  return ownStyle || chosen.department !== "all" || Boolean(chosen.selected)
}
