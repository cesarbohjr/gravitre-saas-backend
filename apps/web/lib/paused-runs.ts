/** Runs that started, then stopped at an approval step of their own. They are decided on the run's page. */
export type PausedRun = { runId: string; name: string; step: string | null; startedAt: string | null; goalId: string | null }

const text = (value: unknown) => (typeof value === "string" && value.trim() ? value.trim() : null)

export function pausedRuns(payload: unknown): PausedRun[] {
  const rows = (payload as { paused_runs?: unknown } | null | undefined)?.paused_runs
  if (!Array.isArray(rows)) return []
  return rows.flatMap((row: Record<string, unknown> | null) => {
    const runId = text(row?.run_id)
    return row && runId
      ? [{ runId, name: text(row.name) ?? "Workflow run", step: text(row.step), startedAt: text(row.started_at), goalId: text(row.goal_id) }]
      : []
  })
}

/** Everything in this answer that waits for a person: requests, and runs stopped partway. */
export function waitingDecisions(payload: unknown): number {
  const requests = (payload as { approvals?: unknown } | null | undefined)?.approvals
  const waiting = Array.isArray(requests)
    ? requests.filter((entry: { status?: unknown } | null) => entry?.status === "pending").length
    : 0
  return waiting + pausedRuns(payload).length
}
