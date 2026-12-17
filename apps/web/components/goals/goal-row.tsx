"use client"

import { useState } from "react"
import Link from "next/link"
import { MoreHorizontal } from "lucide-react"
import type { DemoAssignment } from "@/lib/demo-assignments"
import type { GoalRecord, GoalStatus } from "@/lib/goals-list"
import { GOAL_STATUS_TABS, cadenceLabel, capitalize, departmentLabel, goalMeasure, goalMetrics, goalStatusOf, relatedWorkSummary } from "@/lib/goal-insights"
import { formatBusinessValue, humanizeMetricKey } from "@/lib/dashboard/business-kpis"
import { currentShare } from "@/lib/goals/outcome-ledger"
import { closedLine, measurementStatus, pendingLine } from "@/lib/goals/measurement-status"
import { canPromote, isMeasured, lifecycleAllowed, rowNext, type ProgressRead } from "@/lib/goals/goals-overview"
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

/** Core's verified progress for a measured Goal, or what's missing for any other. Never estimated. */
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
  const measures = measurementStatus(p)
  const primary = p.metrics.find((m) => m.metricKey === p.metricKey) ?? null
  const share = currentShare(p)
  const value = (v: number) => formatBusinessValue(v, primary?.unit, primary?.currency)
  return (
    <div className="go-prog">
      {typeof p.current === "number" ? (
        <p className="go-num">
          <strong>{value(p.current)}</strong>
          {typeof p.target === "number" ? <span>{primary?.unit === "currency" && (!p.targetCurrency || p.targetCurrency !== primary.currency) ? "target" : "of"} {primary?.unit === "currency" ? (p.targetCurrency ? formatBusinessValue(p.target, primary.unit, p.targetCurrency) : `${formatBusinessValue(p.target, primary.unit)} (currency unspecified)`) : value(p.target)}</span> : null}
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
        {/* Pending and closed-without-credit are separate states (Core 907b6b3c1): shown apart, never summed. */}
        {[pendingLine(measures), closedLine(measures)].filter(Boolean).join(" · ") ||
          (typeof p.current === "number" ? "Verified in the source system" : "No verified value from the source system yet")}
      </p>
    </div>
  )
}

/**
 * One Goal as a compact row: what it is, Core's verified progress, its status and one next step.
 * A Core-measured Goal has no lifecycle actions here: Core doesn't offer them for these goals yet,
 * and a direct write would be refused. Status changes for other Goals go through `onSetStatus`.
 */
export function GoalRow({
  goal,
  read,
  related,
  canAdmin,
  onContinue,
  onSetStatus,
  onPromote,
}: {
  goal: GoalRecord
  read: ProgressRead | undefined
  related: DemoAssignment | null
  /** Server-confirmed owner or admin in this workspace. Core enforces the role regardless. */
  canAdmin: boolean
  onContinue: (goal: GoalRecord) => void
  onSetStatus: (goal: GoalRecord, status: GoalStatus) => Promise<void>
  onPromote: (goal: GoalRecord) => void
}) {
  const [confirmCancel, setConfirmCancel] = useState(false)
  const [pending, setPending] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const status = goalStatusOf(goal)
  const metrics = goalMetrics(goal)
  const owner = metrics.ownerName
  const metricName = read?.state === "loaded" ? humanizeMetricKey(read.progress.metricKey) : metrics.metric ? capitalize(metrics.metric) : null
  const promotable = canAdmin && canPromote(goal)
  const lifecycle = lifecycleAllowed(goal)
  const next = rowNext(goal, read, { canPromote: promotable })
  const titleId = `goal-${goal.id}-title`
  const detail = `/goals/${encodeURIComponent(goal.id)}`
  const due = metrics.dueDate ? goalMeasure(goal, null).dueLabel : null
  const sub = [metricName, departmentLabel(goal.department), owner ? `Owned by ${owner.split(/\s+/)[0]}` : null, goal.frequency ? cadenceLabel(goal.frequency) : null, due]
    .filter(Boolean)
    .join(" · ")

  async function setStatus(nextStatus: GoalStatus) {
    if (pending || !lifecycle) return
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
          <Link href={detail}>{goal.objective || "Goal not described"}</Link>
        </h3>
        {sub ? <p className="go-sub">{sub}</p> : null}
        {related ? (
          <p className="go-related">
            Gravitre found related work: {relatedWorkSummary(related)} <Link href={`/assignments/${related.id}`}>Open the assignment</Link>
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
          <button type="button" className="go-next-a" onClick={() => (next.kind === "promote" ? onPromote(goal) : onContinue(goal))}>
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
              <Link href={detail}>Open goal</Link>
            </DropdownMenuItem>
            {promotable ? <DropdownMenuItem onSelect={() => onPromote(goal)}>Make it measurable</DropdownMenuItem> : null}
            {lifecycle ? (
              <>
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
