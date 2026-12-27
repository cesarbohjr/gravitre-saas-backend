"use client"

/**
 * Tool activity for one assistant turn, as a small card: a summary line
 * ("Working · 1 step", "Worked · 2 steps", "Stopped · 1 step didn't finish")
 * and one row per call. Open while anything is running or stopped so the
 * person can see what happened; collapsible once every call has returned.
 */

import { useMemo, useState } from "react"
import { AlertCircle, ChevronDown, Loader2, Wrench } from "lucide-react"
import { AnimatePresence, motion } from "framer-motion"
import { cn } from "@/lib/utils"
import { ToolRow, toolRowLabel, toolRowState, type ToolInvocation } from "@/components/gravitre/assistant/tool-chip"

function steps(count: number) {
  return `${count} step${count === 1 ? "" : "s"}`
}

export function ToolExecutionGroup({
  invocations,
  className,
}: {
  invocations: ToolInvocation[]
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const rowStates = useMemo(() => invocations.map(toolRowState), [invocations])
  const running = rowStates.includes("call")
  const stoppedCount = rowStates.filter((state) => state === "stopped").length
  const issueCount = rowStates.filter((state) => state === "error" || state === "warning").length
  const doneCount = invocations.filter((inv) => inv.state === "result").length

  if (invocations.length === 0) return null

  const state = running ? "running" : stoppedCount > 0 ? "stopped" : issueCount > 0 ? "warning" : "done"
  // One call reads as what it did ("Searched knowledge base"); several as a count.
  const single = invocations.length === 1 ? toolRowLabel(invocations[0]) : null
  const title =
    single ??
    (running
      ? `Working through ${steps(invocations.length)}\u2026`
      : stoppedCount > 0
        ? `Stopped \u00b7 ${steps(stoppedCount)} didn\u2019t finish`
        : `Used ${steps(doneCount)}`)
  const sub = !single && !running && stoppedCount === 0 && issueCount > 0 ? `${issueCount} with no result` : null
  const forcedOpen = !single && (running || stoppedCount > 0)
  const expanded = (open || running || stoppedCount > 0) && (open || !single)
  const Icon = running ? Loader2 : stoppedCount > 0 ? AlertCircle : issueCount > 0 ? AlertCircle : Wrench

  return (
    <div className={cn("gvc-work not-prose", className)} data-state={state} data-tool-group="">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={expanded}
        disabled={forcedOpen || (single !== null && invocations[0].state !== "result")}
        className="gvc-work-head disabled:cursor-default"
      >
        <span className="gvc-work-icon" aria-hidden>
          <Icon className={cn("h-3.5 w-3.5", running && "animate-spin motion-reduce:animate-none")} strokeWidth={2} />
        </span>
        <span className="min-w-0 truncate">
          <span className={cn("gvc-work-title", running && "gvc-shimmer")}>{title}</span>
          {sub ? <span className="gvc-work-sub"> · {sub}</span> : null}
        </span>
        {forcedOpen && single ? null : (
          <ChevronDown
            className={cn("h-3.5 w-3.5 shrink-0 text-[color:var(--gvc-faint)] transition-transform", expanded && "rotate-180")}
            aria-hidden
          />
        )}
      </button>
      <AnimatePresence initial={false}>
        {expanded ? (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            className="overflow-hidden"
          >
            <ul className="gvc-work-rows">
              {invocations.map((invocation) => (
                <ToolRow key={invocation.toolCallId} invocation={invocation} />
              ))}
            </ul>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  )
}
