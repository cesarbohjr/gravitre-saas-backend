"use client"

import { cn } from "@/lib/utils"
import { GRAVITRE_HELPER_PRESENCE_COPY, type GravitreHelperPresence } from "@/lib/gravitre-ai-presence"

/** Tinted header pill, same family as the run outcome page's status pills. */
const TONE: Record<GravitreHelperPresence, "green" | "amber" | "red" | "slate" | "neutral"> = {
  ready: "neutral",
  listening: "green",
  thinking: "green",
  executing: "green",
  needs_approval: "amber",
  complete: "green",
  unconfirmed: "amber",
  partial: "amber",
  not_completed: "red",
  cancelled: "neutral",
  error: "red",
}

const LIVE = new Set<GravitreHelperPresence>(["listening", "thinking", "executing"])

export function GravitreAIPresencePill({
  presence,
  className,
}: {
  presence: GravitreHelperPresence
  className?: string
}) {
  const copy = GRAVITRE_HELPER_PRESENCE_COPY[presence]
  return (
    <span
      className={cn("gvc-pill", className)}
      data-tone={TONE[presence]}
      data-live={LIVE.has(presence) ? "true" : undefined}
      data-gravitre-presence={presence}
    >
      <i aria-hidden />
      {copy.label}
    </span>
  )
}
