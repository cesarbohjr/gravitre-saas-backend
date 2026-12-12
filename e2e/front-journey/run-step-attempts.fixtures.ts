/**
 * Synthetic run readback in two shapes, for directive 7659316621 (Core contract 7659311216, branch-only).
 *
 * OLD: today's payload, no attempt fields. An interrupted attempt is indistinguishable from a running step.
 * NEW: the same rows with Core's optional additive fields, `attemptDisposition` and `supersededBy`.
 * The stored `status` stays "running" with `completedAt: null` on the interrupted row in both shapes.
 */
export const RUN = "run_support_4821"
const at = (iso: string) => iso
export const base = {
  id: RUN, workflow_id: "wf_support_routing", workflow_name: "Support escalation routing",
  environment: "production", triggered_by: "Schedule · hourly", started_at: at("2026-12-12T18:00:00Z"),
}

const interruptedRow = {
  id: "stp_assign_a1", name: "Assign tickets in Zendesk", stepType: "connector", status: "running", orderIndex: 1,
  startedAt: at("2026-12-12T18:00:05Z"), completedAt: null,
}
const settledRow = {
  id: "stp_assign_a2", name: "Assign tickets in Zendesk", stepType: "connector", status: "completed", orderIndex: 1,
  startedAt: at("2026-12-12T18:03:00Z"), completedAt: at("2026-12-12T18:03:04Z"),
}
const readRow = {
  id: "stp_read", name: "Read open P1 tickets", stepType: "source", status: "completed", orderIndex: 0,
  startedAt: at("2026-12-12T18:00:01Z"), completedAt: at("2026-12-12T18:00:03Z"),
}

export const OLD_RUN_DETAIL = {
  run: { ...base, status: "completed", completed_at: at("2026-12-12T18:03:05Z") },
  steps: [readRow, interruptedRow, settledRow],
}

export const NEW_RUN_DETAIL = {
  run: { ...base, status: "completed", completed_at: at("2026-12-12T18:03:05Z") },
  steps: [
    { ...readRow, attemptDisposition: null, supersededBy: null },
    { ...interruptedRow, attemptDisposition: "interrupted", supersededBy: settledRow.id },
    { ...settledRow, attemptDisposition: null, supersededBy: null },
  ],
}

/** A run still in progress: its running step is genuinely running (Core never relabels these). */
export const RUNNING_RUN_DETAIL = {
  run: { ...base, status: "running" },
  steps: [
    { ...readRow, attemptDisposition: null, supersededBy: null },
    { ...interruptedRow, id: "stp_assign_live", attemptDisposition: null, supersededBy: null },
  ],
}

/** `supersededBy` without the interrupted disposition is not enough to call a step history. */
export const SUPERSEDED_ONLY_RUN_DETAIL = {
  run: { ...base, status: "running" },
  steps: [{ ...interruptedRow, id: "stp_assign_odd", attemptDisposition: null, supersededBy: "stp_elsewhere" }],
}

const replayStep = (row: Record<string, unknown>) => ({ kind: "step", name: row.name, status: row.status, stepId: row.id, at: row.startedAt })
export const OLD_OBSERVABILITY = {
  runId: RUN, replay: [replayStep(readRow), replayStep(interruptedRow), replayStep(settledRow)],
  sources: { steps: "workflow_run_steps" }, finalResult: { status: "completed" },
}
export const NEW_OBSERVABILITY = {
  runId: RUN,
  replay: [
    { ...replayStep(readRow), attemptDisposition: null, supersededBy: null },
    { ...replayStep(interruptedRow), attemptDisposition: "interrupted", supersededBy: settledRow.id },
    { ...replayStep(settledRow), attemptDisposition: null, supersededBy: null },
  ],
  sources: { steps: "workflow_run_steps" }, finalResult: { status: "completed" },
}

/**
 * Core's clarified contract (7659338827): `supersededBy` may name a later attempt that `failed` or was
 * `skipped`. The interrupted row links to it; the later row shows its own status.
 */
function withLaterAttempt(status: "failed" | "skipped") {
  const later = { ...settledRow, status, completedAt: at("2026-12-12T18:03:04Z"), ...(status === "failed" ? { errorMessage: "Zendesk rejected the assignment" } : {}) }
  return {
    run: { ...base, status: status === "failed" ? "failed" : "completed", completed_at: at("2026-12-12T18:03:05Z") },
    steps: [
      { ...readRow, attemptDisposition: null, supersededBy: null },
      { ...interruptedRow, attemptDisposition: "interrupted", supersededBy: later.id },
      { ...later, attemptDisposition: null, supersededBy: null },
    ],
  }
}
export const FAILED_REPLACEMENT_RUN_DETAIL = withLaterAttempt("failed")
export const SKIPPED_REPLACEMENT_RUN_DETAIL = withLaterAttempt("skipped")
