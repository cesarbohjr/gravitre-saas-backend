"use client"

import { DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuSeparator } from "@/components/ui/dropdown-menu"
import {
  AI_WORKSPACE_COMPOSITIONS,
  isAiWorkspaceComposition,
  type AiWorkspaceComposition,
  type ResolvedComposition,
} from "@/lib/gravitre-ai-composition"

const LABEL: Record<AiWorkspaceComposition, string> = {
  conversation: "Conversation",
  work: "Work",
  split: "Split",
}

/**
 * Conversation / Work / Split, in the window's menu. It appears with the first piece of work: one usable
 * option is not a choice. An option that can't be used now is disabled and says why.
 */
export function GravitreAICompositionSwitch({
  resolved,
  onChange,
}: {
  resolved: ResolvedComposition
  onChange: (composition: AiWorkspaceComposition) => void
}) {
  if (resolved.available.length < 2) return null
  return (
    <>
      <DropdownMenuRadioGroup
        value={resolved.composition}
        onValueChange={(value) => {
          if (isAiWorkspaceComposition(value)) onChange(value)
        }}
        aria-label="Workspace layout"
        data-gravitre-ai-composition={resolved.composition}
      >
        {AI_WORKSPACE_COMPOSITIONS.map((composition) => {
          const usable = resolved.available.includes(composition)
          return (
            <DropdownMenuRadioItem key={composition} value={composition} disabled={!usable}>
              {LABEL[composition]}
              {usable ? null : <span className="ml-2 text-xs">Not while an approval waits</span>}
            </DropdownMenuRadioItem>
          )
        })}
      </DropdownMenuRadioGroup>
      <DropdownMenuSeparator />
    </>
  )
}
