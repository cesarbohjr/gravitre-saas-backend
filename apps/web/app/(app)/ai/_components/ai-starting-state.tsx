"use client"

import Link from "next/link"
import { Fragment, type RefObject } from "react"
import useSWR from "swr"
import { ChevronDown, Clock, Crosshair, ShieldCheck, Sparkle } from "lucide-react"
import { GravitreMark } from "@/components/brand/gravitre-mark"
import { OrgContextPill } from "@/components/gravitre/assistant/org-context-pill"
import { useOptionalGravitreAIWorkspace } from "@/components/gravitre/ai-workspace-provider"
import { routeContextLabel } from "@/components/gravitre/ai-helper"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useAccountProfile } from "@/hooks/use-account-profile"
import { fetcher as apiFetcher } from "@/lib/fetcher"
import { waitingDecisions } from "@/lib/paused-runs"
import { firstName, greeting } from "@/lib/chat-steps"
import { AI_EXAMPLE_PROMPTS } from "./ai-mode-config"

const MORE_IDEAS = [
  "Find failed workflow runs from the last 24 hours",
  "Summarize our pipeline health and flag stale deals",
  "Which agents are busiest this week?",
]

/**
 * One source for what Gravitre knows before the first message, shared by every window so a small
 * one and full screen never suggest different things.
 */
export function useAiStarters(onInputChange: (value: string) => void, inputRef?: RefObject<HTMLTextAreaElement | null>) {
  const workspace = useOptionalGravitreAIWorkspace()
  const selected = workspace?.pageContext.selected ?? null
  const originPath = workspace?.pageContext.pathname
  const origin = originPath && !originPath.startsWith("/ai") ? routeContextLabel(originPath) : null
  const { data: approvals } = useSWR<{ approvals?: Array<{ status?: string }> }>("/api/approvals", apiFetcher, {
    revalidateOnFocus: false,
    shouldRetryOnError: false,
  })
  const pending = waitingDecisions(approvals)
  const ideas = [
    ...new Set([
      ...(pending > 0 ? ["What should I approve first, and why?"] : []),
      ...MORE_IDEAS,
      ...AI_EXAMPLE_PROMPTS.slice(0, 4).map((prompt) => prompt.text),
    ]),
  ]
  /** Puts the words in the message box. Nothing is sent until the person sends it. */
  const stage = (text: string) => {
    onInputChange(text)
    requestAnimationFrame(() => inputRef?.current?.focus())
  }
  return { selected, origin, pending, ideas, stage }
}

type StartProps = {
  onInputChange: (value: string) => void
  inputRef?: RefObject<HTMLTextAreaElement | null>
  narrow?: boolean
}

/** Above the message box of an empty chat: who it is and what it can draw on. */
export function AiStart({ onInputChange, inputRef, narrow = false }: StartProps) {
  const { selected, origin, pending } = useAiStarters(onInputChange, inputRef)
  const { displayName, email } = useAccountProfile()
  const name = firstName(displayName, email)
  const where = selected?.label ?? origin
  const context = [
    where ? <span key="where">Working with {where}</span> : null,
    narrow ? null : <OrgContextPill key="apps" />,
    pending > 0 ? (
      <Link key="approvals" href="/approvals">
        {pending} {pending === 1 ? "approval" : "approvals"} waiting
      </Link>
    ) : null,
  ].filter(Boolean)

  return (
    <div className="gc-start" data-gravitre-ai-start="">
      <span className="gc-mark">
        <GravitreMark title="" aria-hidden />
      </span>
      <h2 suppressHydrationWarning>
        {narrow ? "What can I do for you?" : `${greeting(new Date().getHours())}${name ? `, ${name}` : ""}. What can I do for you?`}
      </h2>
      {context.length ? (
        <div className="ctx">
          {context.map((part, index) => (
            <Fragment key={index}>
              {index ? <span aria-hidden> · </span> : null}
              {part}
            </Fragment>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/** Below it: a few ways to begin. */
export function AiStartIdeas({ onInputChange, inputRef, narrow = false }: StartProps) {
  const { selected, ideas, stage } = useAiStarters(onInputChange, inputRef)
  const chips = [
    ...(selected ? [{ text: `Tell me what matters about ${selected.label}`, icon: Crosshair }] : []),
    { text: "What changed today?", icon: Clock },
    { text: "What needs my approval?", icon: ShieldCheck },
    ...(narrow ? [] : [{ text: "Build an agent", icon: Sparkle }]),
  ]

  return (
    <div className="gc-chips" role="group" aria-label="Suggested requests">
      {chips.map(({ text, icon: Icon }) => (
        <button key={text} type="button" className="gc-chip" onClick={() => stage(text)}>
          <Icon aria-hidden />
          {text}
        </button>
      ))}
      <DropdownMenu>
        <DropdownMenuTrigger type="button" className="gc-chip">
          More ideas
          <ChevronDown className="!h-3 !w-3 opacity-60" aria-hidden />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="center" className="max-w-[min(420px,calc(100vw-32px))]">
          {narrow ? <DropdownMenuItem onSelect={() => stage("Build an agent")}>Build an agent</DropdownMenuItem> : null}
          {ideas.map((text) => (
            <DropdownMenuItem key={text} onSelect={() => stage(text)}>
              {text}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  )
}
