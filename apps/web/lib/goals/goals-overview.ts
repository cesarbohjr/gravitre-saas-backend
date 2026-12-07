/**
 * Goals overview (Gen 2): one row per Goal with its verified progress and one next step, plus a
 * strip of counts that only adds like with like. Measured Goals are Core objectives; their numbers
 * come from the objective progress read. Nothing here estimates pace or progress.
 */
import type { ObjectiveProgress } from "@/lib/api"
import type { GoalRecord } from "@/lib/goals-list"
import { goalMetrics, goalSetupChecklist, goalStatusOf } from "@/lib/goal-insights"
import { activityFromProgress } from "@/lib/objectives/objective-activity"
import { nextAction } from "@/lib/goals/outcome-ledger"

export type ProgressRead =
  | { state: "loading" }
  | { state: "failed" }
  | { state: "loaded"; progress: ObjectiveProgress }

/** Measured: Core counts verified results for it. Unmeasured: a Goal without a measure yet. */
export function isMeasured(goal: GoalRecord): boolean {
  return goal.category === "objective" || goalMetrics(goal).isObjective
}

const OPEN = new Set(["draft", "active", "paused"])

export type OverviewStats = {
  /** Open Goals Core measures. */
  measured: number
  /** Measured Goals whose own Plays produced a verified change on the main number. */
  movedByVerified: number | null
  /** Actions done for measured Goals that the source system hasn't confirmed. Not progress. */
  awaiting: number | null
  /** Open Goals with no measure yet: Gravitre can't count results for them. */
  needANumber: number
  /** How many measured Goals' progress couldn't be read; their numbers are left out, not zeroed. */
  unread: number
}

export function overviewStats(goals: GoalRecord[], reads: Record<string, ProgressRead>): OverviewStats {
  const open = goals.filter((g) => OPEN.has(goalStatusOf(g)))
  const measured = open.filter(isMeasured)
  let moved = 0
  let awaiting = 0
  let loaded = 0
  let unread = 0
  for (const g of measured) {
    const r = reads[g.id]
    if (!r || r.state === "loading") continue
    if (r.state === "failed") {
      unread += 1
      continue
    }
    loaded += 1
    const p = r.progress
    const own = p.attributedToObjective?.[p.metricKey]
    if (typeof own === "number" && Number.isFinite(own) && own !== 0) moved += 1
    awaiting += Number.isFinite(p.actionsAwaitingVerification) ? p.actionsAwaitingVerification : 0
  }
  const anyLoaded = loaded > 0
  return {
    measured: measured.length,
    movedByVerified: anyLoaded ? moved : measured.length === 0 ? 0 : null,
    awaiting: anyLoaded ? awaiting : measured.length === 0 ? 0 : null,
    needANumber: open.filter((g) => !isMeasured(g)).length,
    unread,
  }
}

export type RowNext =
  | { kind: "continue"; label: string }
  | { kind: "measure"; label: string }
  | { kind: "link"; label: string; href: string }

/** One next step per Goal row, from the Goal's own state and, for measured Goals, Core's progress. */
export function rowNext(goal: GoalRecord, read: ProgressRead | undefined): RowNext {
  const status = goalStatusOf(goal)
  const detail = `/goals/${encodeURIComponent(goal.id)}`
  if (status === "draft") {
    const checklist = goalSetupChecklist(goal)
    return { kind: "continue", label: `Finish setup · ${checklist.filter((c) => c.done).length} of ${checklist.length}` }
  }
  if (status === "completed" || status === "cancelled") return { kind: "link", label: "See what was verified", href: detail }
  if (!isMeasured(goal)) return { kind: "measure", label: "Add a measure" }
  if (!read || read.state !== "loaded") return { kind: "link", label: "Open goal", href: detail }
  const action = nextAction({ progress: read.progress, entries: [], activity: activityFromProgress(read.progress.activity) })
  if ("href" in action) return { kind: "link", label: action.cta, href: action.href }
  switch (action.kind) {
    case "start":
      return { kind: "link", label: action.title === "Start the plan" ? "Start the plan" : "See the plan", href: `${detail}#plan` }
    case "wait":
      return { kind: "link", label: "Waiting on verification", href: `${detail}#ledger` }
    case "reached":
      return { kind: "link", label: "Target reached · see results", href: `${detail}#ledger` }
    default:
      return { kind: "link", label: "Set a target", href: detail }
  }
}

export type PendingApproval = { id: string; title: string; requestedBy: string | null; requestedAt: string | null }

/** Pending approvals from GET /api/approvals (object or bare list), newest first. */
export function pendingApprovals(data: unknown): PendingApproval[] | null {
  const list = Array.isArray(data) ? data : data && typeof data === "object" && Array.isArray((data as { approvals?: unknown }).approvals) ? (data as { approvals: unknown[] }).approvals : null
  if (!list) return null
  return list
    .filter((a): a is Record<string, unknown> => Boolean(a) && typeof a === "object")
    .filter((a) => !a.status || a.status === "pending")
    .flatMap((a) => {
      const id = typeof a.id === "string" ? a.id : null
      if (!id) return []
      return [{
        id,
        title: typeof a.title === "string" && a.title.trim() ? a.title.trim() : "A decision is waiting",
        requestedBy: typeof a.requestedBy === "string" ? a.requestedBy : null,
        requestedAt: typeof a.requestedAt === "string" ? a.requestedAt : null,
      }]
    })
    .sort((a, b) => (b.requestedAt ?? "").localeCompare(a.requestedAt ?? ""))
}
