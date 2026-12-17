import type { ObjectiveProgress, ObjectiveResearchControl } from "@/lib/api"

/** Only the scoped GET response can render a decision; never infer one from a plan or metric. */
export function researchControl(progress: ObjectiveProgress): ObjectiveResearchControl | null {
  const c=progress.researchControl
  if (!c || progress.status !== "draft" || c.executionAuthorized !== false || c.objectiveId !== progress.objectiveId ||
      !progress.revisionId || c.revisionId !== progress.revisionId || !/^[a-f0-9]{64}$/.test(c.evidenceFingerprint) ||
      !["confirm_target","enable_continuation"].includes(c.kind) || !Number.isFinite(c.target?.value) || c.target.value <= 0 ||
      !/^[A-Z]{3}$/.test(c.target.currency) || c.target.window?.kind !== "dated" || c.target.window.timezone !== "UTC") return null
  return c
}
