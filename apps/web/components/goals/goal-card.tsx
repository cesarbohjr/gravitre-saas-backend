"use client"

import Link from "next/link"
import type { GoalRecord } from "@/lib/goals-list"
import { capitalize, departmentLabel, goalMeasure } from "@/lib/goal-insights"
import { verifiedShare } from "@/lib/goals/outcome-ledger"
import type { ProgressRead } from "@/lib/goals/goals-overview"

/**
 * A Goal on the board view. Progress comes from the page's workspace-keyed read; the bar is drawn
 * only for verified progress whose direction is known.
 */
export function GoalBoardCard({ goal, read }: { goal: GoalRecord; read?: ProgressRead }) {
  const verified = read?.state === "loaded" && typeof read.progress.current === "number" ? read.progress.current : null
  const measure = goalMeasure(goal, verified)
  const share = read?.state === "loaded" ? verifiedShare(read.progress) : null
  const dept = departmentLabel(goal.department)
  return (
    <Link href={`/goals/${goal.id}`} className="gv-card gv-board-card">
      <div className="t">{goal.objective || "Goal not described"}</div>
      <div className="s">
        {[dept, goal.priority ? `${capitalize(goal.priority)} priority` : null, measure.dueLabel].filter(Boolean).join(" · ")}
      </div>
      {share !== null ? (
        <div className="gv-goal-bar" style={{ marginTop: 10, height: 6 }} aria-hidden>
          <div style={{ width: `${share * 100}%` }} />
        </div>
      ) : null}
    </Link>
  )
}
