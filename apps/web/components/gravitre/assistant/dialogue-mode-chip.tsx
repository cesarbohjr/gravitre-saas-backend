"use client"

import { cn } from "@/lib/utils"
import { DIALOGUE_MODE_LABELS } from "@/lib/dialogue-mode-labels"

export function DialogueModeChip({
  mode,
  toolActivity,
  className,
}: {
  mode?: string | null
  toolActivity?: string | null
  className?: string
}) {
  const resolved =
    toolActivity ??
    (mode ? DIALOGUE_MODE_LABELS[mode] ?? mode.replace(/_/g, " ") : null)
  if (!resolved) return null

  return <p className={cn("gc-note mt-0", className)}>{resolved}</p>
}
