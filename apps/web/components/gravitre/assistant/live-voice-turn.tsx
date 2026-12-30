"use client"

import { useEffect, useRef } from "react"
import { AssistantMarkdown } from "@/components/gravitre/assistant/assistant-markdown"
import { GravitreChatAvatar } from "@/components/gravitre/assistant/gravitre-chat-avatar"
import { CHAT_ASSISTANT_BUBBLE_CLASS, CHAT_BUBBLE_BASE_CLASS, CHAT_PROSE_CLASS, CHAT_ROLE_LABEL_CLASS, CHAT_USER_BUBBLE_CLASS } from "@/lib/chat-typography"
import { polishAssistantText } from "@/lib/plain-english"
import { cn } from "@/lib/utils"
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
    <div ref={end} className="flex flex-col gap-6" data-live-voice-turn>
      <div className="flex flex-row-reverse gap-2">
        <div className="flex min-w-0 max-w-[min(720px,90%)] flex-col items-end">
          <p className={CHAT_ROLE_LABEL_CLASS}>You</p>
          <div className={cn(CHAT_BUBBLE_BASE_CLASS, CHAT_USER_BUBBLE_CLASS)}>
            <p className="whitespace-pre-wrap">{shown.said}</p>
          </div>
        </div>
      </div>
      {shown.answer.trim() ? (
        <div className="flex gap-2">
          <GravitreChatAvatar state="speaking" title="Answering" />
          <div className="flex min-w-0 max-w-[min(720px,90%)] flex-col items-start">
            <p className={CHAT_ROLE_LABEL_CLASS}>{assistantLabel}</p>
            <div className={cn(CHAT_BUBBLE_BASE_CLASS, CHAT_ASSISTANT_BUBBLE_CLASS)}>
              <div className={CHAT_PROSE_CLASS}>
                <AssistantMarkdown>{polishAssistantText(shown.answer)}</AssistantMarkdown>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  )
}
