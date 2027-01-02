"use client"

import { useEffect, useRef } from "react"
import { AssistantMarkdown } from "@/components/gravitre/assistant/assistant-markdown"
import { polishAssistantText } from "@/lib/plain-english"
import { useVoiceLive } from "@/lib/voice-live-sound"
import { liveVoiceTurn } from "@/lib/voice-live-turn"

/** What Voice heard, and its answer as it's being said. The finished turn takes its place in the conversation. */
export function LiveVoiceTurnRow({ conversationId, assistantLabel }: { conversationId?: string | null; assistantLabel?: string }) {
  const turn = useVoiceLive(liveVoiceTurn)
  const shown = turn && turn.conversationId === (conversationId ?? null) ? turn : null
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (shown) end.current?.scrollIntoView?.({ block: "nearest" })
  }, [shown])
  if (!shown) return null
  return (
    // Not announced: it's already being spoken, and the finished turn is in the conversation.
    <div ref={end} className="flex flex-col gap-[26px]" data-live-voice-turn>
      <div className="gc-turn" data-role="user">
        <span className="sr-only">You said</span>
        <div className="gc-u">
          <p className="whitespace-pre-wrap">{shown.said}</p>
        </div>
      </div>
      {shown.answer.trim() ? (
        <div className="gc-turn" data-role="assistant">
          <span className="sr-only">{assistantLabel} answered</span>
          <div className="gc-a">
            <AssistantMarkdown>{polishAssistantText(shown.answer, { markdown: true })}</AssistantMarkdown>
          </div>
        </div>
      ) : null}
    </div>
  )
}
