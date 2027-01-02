"use client"

import {
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
} from "@/components/ui/dropdown-menu"
import { CHAT_BACKGROUND_THEMES, type ChatBackgroundId } from "@/lib/chat-background-themes"

/** The Chat background, as a choice inside the More menu. */
export function ChatBackgroundItems({
  value,
  onChange,
}: {
  value: ChatBackgroundId
  onChange: (id: ChatBackgroundId) => void
}) {
  return (
    <DropdownMenuSub>
      <DropdownMenuSubTrigger>Chat background</DropdownMenuSubTrigger>
      <DropdownMenuSubContent className="w-48">
        <DropdownMenuRadioGroup value={value} onValueChange={(id) => onChange(id as ChatBackgroundId)}>
          {CHAT_BACKGROUND_THEMES.map((theme) => (
            <DropdownMenuRadioItem key={theme.id} value={theme.id} title={theme.description} className="justify-between gap-2">
              {theme.label}
              {theme.tile ? (
                <span aria-hidden className="ml-auto flex">
                  {(["light", "dark"] as const).map((look) => (
                    <span
                      key={look}
                      className={`h-6 w-10 rounded border border-border ${look === "light" ? "dark:hidden" : "hidden dark:block"}`}
                      style={{ backgroundImage: `url(/patterns/${theme.tile![look]})`, backgroundSize: "60px 60px" }}
                    />
                  ))}
                </span>
              ) : null}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuSubContent>
    </DropdownMenuSub>
  )
}
