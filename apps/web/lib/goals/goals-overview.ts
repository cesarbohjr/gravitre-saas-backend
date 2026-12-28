/**
 * Goals overview (Gen 2): one row per Goal with Core's verified progress and one next step, plus a
 * strip of counts that only adds like with like. Measured Goals are the ones Core itself treats as
 * canonical (`category === "objective"`); their numbers come from the scoped objective progress
 * read. Nothing here estimates pace or progress, and an unknown is never counted as zero.
 */
import type { ObjectiveProgress } from "@/lib/api"
import type { GoalRecord } from "@/lib/goals-list"
import { goalSetupChecklist, goalStatusOf } from "@/lib/goal-insights"
import { attributedValue, buildLedger, nextAction } from "@/lib/goals/outcome-ledger"
import { normalizeApprovals, type Approval } from "@/components/approvals/decision-queue/model"

/** Core `GOAL_CATEGORY`. Core resolves, measures and runs only these as canonical goals. */
export const CANONICAL_GOAL_CATEGORY = "objective"

export type ProgressRead =
  | { state: "loading" }
  | { state: "failed" }
  | { state: "loaded"; progress: ObjectiveProgress }

/** Measured: Core counts verified results for it. Anything else is a Goal without a measure yet. */
export function isMeasured(goal: Pick<GoalRecord, "category">): boolean {
  return goal.category === CANONICAL_GOAL_CATEGORY
}

/**
 * Core's CR-1 can make a legacy Goal measurable in place only while it is a draft with a usable
 * statement (3–800 characters). Owners and admins only: callers gate on the role too.
 */
export function canPromote(goal: GoalRecord): boolean {
  if (isMeasured(goal) || goalStatusOf(goal) !== "draft") return false
  const statement = goal.objective?.trim() ?? ""
  return statement.length >= 3 && statement.length <= 800 && Boolean(goal.updatedAt)
}

/**
 * Core has no lifecycle route for canonical goals, and the goal tables refuse direct writes to
 * them. So pause, resume, complete, cancel, reopen and edit are offered only for other Goals.
 */
export function lifecycleAllowed(goal: GoalRecord): boolean {
  return !isMeasured(goal)
}

const OPEN = new Set(["draft", "active", "paused"])

export type OverviewStats = {
  /** Open Goals Core measures. */
  measured: number
  /** Measured Goals with a complete, non-zero verified total from their own Plays. Null until known. */
  movedByVerified: number | null
  /** Done for measured Goals, not yet confirmed by the source system. Not progress. */
  awaiting: number | null
  /** Open Goals with no measure yet: Gravitre can't count results for them. */
  needANumber: number
  /** Measured Goals whose verified total is incomplete or unknown; left out, never zeroed. */
  unknown: number
}

export function overviewStats(goals: GoalRecord[], reads: Record<string, ProgressRead>): OverviewStats {
  const open = goals.filter((g) => OPEN.has(goalStatusOf(g)))
  const measured = open.filter(isMeasured)
  let moved = 0
  let awaiting = 0
  let loaded = 0
  let unknown = 0
  for (const g of measured) {
    const r = reads[g.id]
    if (!r || r.state === "loading") continue
    if (r.state === "failed") {
      unknown += 1
      continue
    }
    loaded += 1
    const p = r.progress
    const total = attributedValue(p, p.metricKey)
    // An incomplete signed total can still change sign or return to zero: not counted either way.
    if (total.state !== "measured") unknown += 1
    else if (total.value !== 0) moved += 1
    awaiting += Number.isFinite(p.actionsAwaitingVerification) ? p.actionsAwaitingVerification : 0
  }
  const anyLoaded = loaded > 0
  return {
    measured: measured.length,
    movedByVerified: anyLoaded ? moved : measured.length === 0 ? 0 : null,
    awaiting: anyLoaded ? awaiting : measured.length === 0 ? 0 : null,
    needANumber: open.filter((g) => !isMeasured(g)).length,
    unknown,
  }
}

export type RowNext =
  | { kind: "continue"; label: string }
  | { kind: "promote"; label: string }
  | { kind: "link"; label: string; href: string }

/** One next step per Goal row, from the Goal's own state and, for measured Goals, Core's progress. */
export function rowNext(goal: GoalRecord, read: ProgressRead | undefined, opts: { canPromote?: boolean } = {}): RowNext {
  const status = goalStatusOf(goal)
  const detail = `/goals/${encodeURIComponent(goal.id)}`
  if (!isMeasured(goal)) {
    if (status === "draft" && opts.canPromote && canPromote(goal)) return { kind: "promote", label: "Make it measurable" }
    if (status === "draft") {
      const checklist = goalSetupChecklist(goal)
      return { kind: "continue", label: `Finish setup (${checklist.filter((c) => c.done).length} of ${checklist.length} done)` }
    }
    return { kind: "link", label: "Open goal", href: detail }
  }
  if (status === "completed" || status === "cancelled") return { kind: "link", label: "See what was verified", href: `${detail}#ledger` }
  if (!read || read.state !== "loaded") return { kind: "link", label: "Open goal", href: detail }
  const action = nextAction({ progress: read.progress, runs: buildLedger(read.progress.linkedRecords) })
  if ("href" in action) return { kind: "link", label: action.cta, href: action.href }
  switch (action.kind) {
    case "start":
      return { kind: "link", label: action.title === "Start the plan" ? "Start the plan" : "See the plan", href: `${detail}#plan` }
    case "wait":
      return { kind: "link", label: "See what’s being confirmed", href: `${detail}#ledger` }
    case "reached":
      return { kind: "link", label: "Target reached, see results", href: `${detail}#ledger` }
    default:
      return { kind: "link", label: "Open goal", href: detail }
  }
}

/**
 * Pending decisions from the approvals queue's own scoped read, parsed by the approvals model so
 * both views agree. Null while the queue hasn't loaded: then the rail shows nothing, not "none".
 */
export function pendingApprovals(data: unknown): Approval[] | null {
  if (data === undefined || data === null) return null
  return normalizeApprovals(data)
    .filter((a) => a.status === "pending")
    .sort((a, b) => (b.requestedAt ?? "").localeCompare(a.requestedAt ?? ""))
}
