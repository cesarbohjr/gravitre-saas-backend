"use client"

/** The work behind an answer. Shown step by step while it runs, then folded into one line that opens. */

import { useState } from "react"
import { ChevronRight } from "lucide-react"
import { cn } from "@/lib/utils"
import { ThinkingRow } from "@/components/gravitre/agent-ui/thinking-row"
import { ToolChip, getToolOutcome, type ToolInvocation } from "@/components/gravitre/assistant/tool-chip"

export function ToolExecutionGroup({
  invocations,
  current,
  waitingForApproval = false,
  className,
}: {
  invocations: ToolInvocation[]
  /** What is happening now, while the answer hasn't started. */
  current?: string
  /** The work stopped at a decision, so the list ends with that. */
  waitingForApproval?: boolean
  className?: string
}) {
  const [open, setOpen] = useState(false)
  if (invocations.length === 0) return null

  const running = Boolean(current) || invocations.some((inv) => inv.state === "call")
  const failed = invocations.filter(
    (inv) => inv.state === "result" && getToolOutcome(inv.toolName, inv.result) === "error",
  ).length
  const label = failed
    ? `${failed} step${failed === 1 ? "" : "s"} didn’t finish`
    : `Used ${invocations.length} step${invocations.length === 1 ? "" : "s"}`

  return (
    <div className={cn("gc-steps not-prose", className)}>
      {running ? (
        <ThinkingRow label={current ?? "Working"} active />
      ) : (
        <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className="gc-steps-h">
          <ChevronRight aria-hidden />
          {label}
        </button>
      )}
      {open || running ? (
        <div className="gc-steps-b">
          {invocations.map((invocation) => (
            <ToolChip key={invocation.toolCallId} invocation={invocation} />
          ))}
          {waitingForApproval ? (
            <div className="gc-step">
              <i data-state="run" aria-hidden />
              Stopped for approval
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
