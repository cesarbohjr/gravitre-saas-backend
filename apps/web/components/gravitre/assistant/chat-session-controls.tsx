"use client"

/**
 * Who answers and how: department, response style, speed and spoken voice, in one menu behind the
 * name on the message box.
 */

import { ChevronDown } from "lucide-react"
import { GravitreMark } from "@/components/brand/gravitre-mark"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { DEPARTMENT_ALL, DEPARTMENT_OPTIONS } from "@/lib/department-context"
import { DepartmentGlyph } from "@/components/agents/department-icon"
import { CHAT_PERSONA_OPTIONS, resolveChatPersonaLabel } from "@/lib/chat-personas"

export type ChatSpeed = "fast" | "deep"

export type ChatSessionControlsProps = {
  /** The agent this Chat is with, or Gravitre itself. */
  name: string
  department: string
  onDepartmentChange: (value: string) => void
  persona: string
  onPersonaChange: (value: string) => void
  personaDisabled?: boolean
  chatMode: ChatSpeed
  onChatModeChange: (value: ChatSpeed) => void
  /** Spoken voice. Left out when there is nothing to choose. */
  voice?: {
    label: string
    value: string
    options: Array<{ value: string; label: string; detail?: string }>
    onChange: (value: string) => void
    disabled?: boolean
    loading?: boolean
  } | null
}

const SPEED_LABEL: Record<ChatSpeed, string> = { fast: "Fast", deep: "Agent" }

function Choice({ label, value, disabled }: { label: string; value: string; disabled?: boolean }) {
  return (
    <DropdownMenuSubTrigger disabled={disabled} className="gap-3">
      <span className="flex min-w-0 flex-1 items-baseline justify-between gap-4">
        <span className="whitespace-nowrap">{label}</span>
        <span className="truncate text-muted-foreground">{value}</span>
      </span>
    </DropdownMenuSubTrigger>
  )
}

export function ChatSessionControls({
  name,
  department,
  onDepartmentChange,
  persona,
  onPersonaChange,
  personaDisabled,
  chatMode,
  onChatModeChange,
  voice,
}: ChatSessionControlsProps) {
  const dept = DEPARTMENT_OPTIONS.find((o) => o.id === department)?.label ?? department
  const scoped = Boolean(department) && department !== DEPARTMENT_ALL
  const style = resolveChatPersonaLabel(persona)

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        type="button"
        className="gc-tb"
        aria-label={`${name}. ${dept}, ${style}, ${SPEED_LABEL[chatMode]}. Change how this chat answers`}
      >
        <span className="gc-mark">
          <GravitreMark title="" aria-hidden />
        </span>
        <span className="nm">{scoped ? `${name} · ${dept}` : name}</span>
        <ChevronDown className="!h-3 !w-3 opacity-60" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" side="top" className="w-72">
        <DropdownMenuSub>
          <Choice label="Department" value={dept} />
          <DropdownMenuSubContent className="max-h-80 w-56 overflow-y-auto">
            <DropdownMenuRadioGroup value={department} onValueChange={onDepartmentChange}>
              {DEPARTMENT_OPTIONS.map((option) => (
                <DropdownMenuRadioItem key={option.id} value={option.id} className="gap-2">
                  {option.id === DEPARTMENT_ALL ? null : <DepartmentGlyph department={option.id} size={13} />}
                  {option.label}
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuSubContent>
        </DropdownMenuSub>
        <DropdownMenuSub>
          <Choice label="Response style" value={style} disabled={personaDisabled} />
          <DropdownMenuSubContent className="w-56">
            <DropdownMenuRadioGroup value={persona} onValueChange={onPersonaChange}>
              {CHAT_PERSONA_OPTIONS.map((option) => (
                <DropdownMenuRadioItem key={option.key} value={option.key}>
                  {option.label}
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuSubContent>
        </DropdownMenuSub>
        <DropdownMenuSub>
          <Choice label="Speed" value={SPEED_LABEL[chatMode]} />
          <DropdownMenuSubContent className="w-64">
            <DropdownMenuRadioGroup value={chatMode} onValueChange={(v) => onChatModeChange(v as ChatSpeed)}>
              <DropdownMenuRadioItem value="fast">Fast: quicker, simpler answers</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="deep">Agent: can use your connected apps</DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
          </DropdownMenuSubContent>
        </DropdownMenuSub>
        {voice ? (
          <DropdownMenuSub>
            <Choice label="Spoken voice" value={voice.loading ? "Loading…" : voice.label} disabled={voice.disabled || voice.loading} />
            <DropdownMenuSubContent className="max-h-80 w-72 overflow-y-auto">
              <p className="px-2 py-1.5 text-xs text-muted-foreground">How replies sound. Response style is how they’re written.</p>
              <DropdownMenuRadioGroup value={voice.value} onValueChange={voice.onChange}>
                {voice.options.map((option) => (
                  <DropdownMenuRadioItem key={option.value} value={option.value}>
                    <span className="flex min-w-0 flex-col">
                      <span className="truncate">{option.label}</span>
                      {option.detail ? <span className="truncate text-xs text-muted-foreground">{option.detail}</span> : null}
                    </span>
                  </DropdownMenuRadioItem>
                ))}
              </DropdownMenuRadioGroup>
              {voice.options.length < 2 ? (
                <p className="px-2 py-1.5 text-xs text-muted-foreground">
                  No agent has its own voice yet. An admin can choose one on the agent’s page.
                </p>
              ) : null}
            </DropdownMenuSubContent>
          </DropdownMenuSub>
        ) : null}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <a href="/ai/help/control">How Gravitre keeps you in control</a>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
