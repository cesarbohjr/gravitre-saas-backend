"use client"

import { useState } from "react"
import Link from "next/link"
import { MoreHorizontal } from "lucide-react"
import type { DemoAssignment } from "@/lib/demo-assignments"
import type { GoalRecord, GoalStatus } from "@/lib/goals-list"
import { GOAL_STATUS_TABS, cadenceLabel, capitalize, departmentLabel, goalMeasure, goalMetrics, goalStatusOf, relatedWorkSummary } from "@/lib/goal-insights"
import { formatBusinessValue, humanizeMetricKey } from "@/lib/dashboard/business-kpis"
import { verifiedShare } from "@/lib/goals/outcome-ledger"
import { isMeasured, rowNext, type ProgressRead } from "@/lib/goals/goals-overview"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

function statusLabel(status: GoalStatus | "unreported"): string {
  if (status === "unreported") return "Status not reported"
  return GOAL_STATUS_TABS.find((t) => t.id === status)?.label ?? capitalize(status)
}

const formatNumber = (value: number) => value.toLocaleString(undefined, { maximumFractionDigits: 2 })

/** Verified progress for a measured Goal, or what's missing for any other. Never estimated. */
function Progress({ goal, read }: { goal: GoalRecord; read: ProgressRead | undefined }) {
  if (!isMeasured(goal)) {
    const measure = goalMeasure(goal, null)
    if (goalStatusOf(goal) === "draft" && measure.current !== null) {
      return (
        <div className="go-prog">
          <p className="go-num">
            <strong>{formatNumber(measure.current)}</strong>
            {measure.target !== null ? <span>of {formatNumber(measure.target)}</span> : null}
          </p>
          <p className="go-sub2">Starting value. Nothing has run yet.</p>
        </div>
      )
    }
    return (
      <div className="go-prog">
        <p className="go-flag">Needs a number</p>
        <p className="go-sub2">Gravitre can&rsquo;t count results for a goal without a measure.</p>
      </div>
    )
  }
  if (!read || read.state === "loading") {
    return (
      <div className="go-prog" aria-busy="true">
        <p className="go-sub2">Reading verified progress…</p>
      </div>
    )
  }
  if (read.state === "failed") {
    return (
      <div className="go-prog">
        <p className="go-flag muted">Progress unavailable</p>
        <p className="go-sub2">Couldn&rsquo;t read it right now. Open the goal to retry.</p>
      </div>
    )
  }
  const p = read.progress
  const primary = p.metrics.find((m) => m.metricKey === p.metricKey) ?? null
  const share = verifiedShare(p)
  const value = (v: number) => formatBusinessValue(v, primary?.unit, primary?.currency)
  return (
    <div className="go-prog">
      {typeof p.current === "number" ? (
        <p className="go-num">
          <strong>{value(p.current)}</strong>
          {typeof p.target === "number" ? <span>of {value(p.target)}</span> : null}
        </p>
      ) : (
        <p className="go-flag muted">Not verified yet</p>
      )}
      {share !== null ? (
        <div
          className="go-bar"
          role="meter"
          aria-label={`Verified progress toward the target for ${goal.objective}`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(share * 100)}
        >
          <span style={{ width: `${share * 100}%` }} />
        </div>
      ) : null}
      <p className="go-sub2">
        {p.actionsAwaitingVerification > 0
          ? `${p.actionsAwaitingVerification} awaiting confirmation, not counted`
          : typeof p.current === "number"
            ? "Verified in the source system"
            : "No verified value from the source system yet"}
      </p>
    </div>
  )
}

/**
 * One Goal as a compact ledger row: what it is, its verified progress, its status and one next
 * step. Status changes go through the goal API (the page's onSetStatus); nothing is assumed.
 */
export function GoalRow({
  goal,
  read,
  related,
  onContinue,
  onSetStatus,
}: {
  goal: GoalRecord
  read: ProgressRead | undefined
  related: DemoAssignment | null
  onContinue: (goal: GoalRecord) => void
  onSetStatus: (goal: GoalRecord, status: GoalStatus) => Promise<void>
}) {
  const [confirmCancel, setConfirmCancel] = useState(false)
  const [pending, setPending] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const status = goalStatusOf(goal)
  const metrics = goalMetrics(goal)
  const owner = metrics.ownerName
  const metricName = read?.state === "loaded" ? humanizeMetricKey(read.progress.metricKey) : metrics.metric ? capitalize(metrics.metric) : null
  const next = rowNext(goal, read)
  const titleId = `goal-${goal.id}-title`
  const due = metrics.dueDate ? goalMeasure(goal, null).dueLabel : null
  const sub = [metricName, departmentLabel(goal.department), owner ? `Owned by ${owner.split(/\s+/)[0]}` : null, goal.frequency ? cadenceLabel(goal.frequency) : null, due]
    .filter(Boolean)
    .join(" · ")

  async function setStatus(nextStatus: GoalStatus) {
    if (pending) return
    setPending(true)
    setActionError(null)
    try {
      await onSetStatus(goal, nextStatus)
      setConfirmCancel(false)
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Could not update this goal. Try again.")
    } finally {
      setPending(false)
    }
  }

  return (
    <li className="go-row" aria-labelledby={titleId} data-status={status}>
      <div className="go-what">
        <h3 id={titleId}>
          <Link href={`/goals/${goal.id}`}>{goal.objective || "Goal not described"}</Link>
        </h3>
        {sub ? <p className="go-sub">{sub}</p> : null}
        {related ? (
          <p className="go-related">
            Gravitre found related work: {relatedWorkSummary(related)}{" "}
            <Link href={`/assignments/${related.id}`}>Open the assignment</Link>
          </p>
        ) : null}
      </div>
      <Progress goal={goal} read={read} />
      <div className="go-status">
        <span className="gv-pill neutral">
          <span className="gv-sdot" data-status={status} aria-hidden />
          {statusLabel(status)}
        </span>
      </div>
      <div className="go-next">
        <span className="go-next-k">Next</span>
        {next.kind === "link" ? (
          <Link href={next.href} className="go-next-a">
            {next.label}
          </Link>
        ) : (
          <button type="button" className="go-next-a" onClick={() => onContinue(goal)}>
            {next.label}
          </button>
        )}
      </div>
      <div className="go-menu">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button type="button" className="gv-iconbtn more" aria-label={`More actions for ${goal.objective || "this goal"}`} disabled={pending}>
              <MoreHorizontal className="size-[18px]" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem asChild>
              <Link href={`/goals/${goal.id}`}>Open goal</Link>
            </DropdownMenuItem>
            {status !== "cancelled" ? <DropdownMenuItem onSelect={() => onContinue(goal)}>{status === "draft" ? "Continue setup" : "Edit goal"}</DropdownMenuItem> : null}
            {status === "active" ? <DropdownMenuItem onSelect={() => void setStatus("paused")}>Pause goal</DropdownMenuItem> : null}
            {status === "paused" ? <DropdownMenuItem onSelect={() => void setStatus("active")}>Resume goal</DropdownMenuItem> : null}
            {status === "active" || status === "paused" ? <DropdownMenuItem onSelect={() => void setStatus("completed")}>Mark completed</DropdownMenuItem> : null}
            {status === "cancelled" || status === "completed" ? <DropdownMenuItem onSelect={() => void setStatus("draft")}>Reopen as draft</DropdownMenuItem> : null}
            {status === "draft" || status === "active" || status === "paused" ? (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => setConfirmCancel(true)}>Cancel goal</DropdownMenuItem>
              </>
            ) : null}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      {confirmCancel ? (
        <div className="go-confirm" role="alertdialog" aria-label="Cancel this goal">
          <div>
            <strong>Cancel this goal?</strong> It stays in the Cancelled tab with its plan. You can reopen it as a draft later.
          </div>
          <div className="go-confirm-actions">
            <button type="button" className="gv-btn danger sm" disabled={pending} onClick={() => void setStatus("cancelled")}>
              Cancel goal
            </button>
            <button type="button" className="gv-btn plain sm" disabled={pending} onClick={() => setConfirmCancel(false)}>
              Keep goal
            </button>
          </div>
        </div>
      ) : null}
      {actionError ? (
        <p role="alert" className="go-error">
          {actionError}
        </p>
      ) : null}
    </li>
  )
}
