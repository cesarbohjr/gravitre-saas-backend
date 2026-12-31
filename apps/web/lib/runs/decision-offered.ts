/**
 * Which decision a run's page offers this person: whether it may start, or whether a step inside it may go on.
 * For the controls only. Core checks every decision for itself.
 */
export function decisionOffered(
  run: { status: string; fromGoal?: boolean; viewerCanApprove?: boolean; viewerCanReject?: boolean; startedByViewer?: boolean },
  mayApproveChanges: boolean,
): "start" | "step" | null {
  if (!mayApproveChanges) return null
  // Someone who isn't an approver can still reject a run that hasn't started.
  if (run.status === "pending_approval") return "start"
  // Inside a run, only its approvers may decide the step. Whoever asked for a Goal's run can still reject it,
  // unless its plan carries on into a change after a rejection.
  if (run.status === "awaiting_approval") return run.viewerCanApprove !== false || (run.fromGoal && run.startedByViewer && run.viewerCanReject !== false) ? "step" : null
  return null
}
