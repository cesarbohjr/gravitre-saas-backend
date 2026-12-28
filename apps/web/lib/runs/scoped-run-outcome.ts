import { plainLabel } from "@/lib/display-names"
import type { BusinessOutcomeDto } from "@/components/gravitre/business-outcome/business-outcome-view"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { runDetailRefreshInterval } from "@/lib/runs/run-outcome-display"

/** The run endpoint is already organization-scoped by Core. Check the returned
 * run and environment too so this view cannot join two different runs/scopes. */
export function runMatchesWorkspace(
  run: { id?: unknown; environment?: unknown } | null | undefined,
  id: string,
  scope: RequestWorkspaceScope,
): boolean {
  return Boolean(run && run.id === id && run.environment === scope.environment)
}

/** The canonical BusinessOutcome DTO does not provide an environment field.
 * Its request must be pinned to the same workspace as the validated run. */
export function outcomeMatchesRun(
  outcome: { id?: unknown; orgId?: unknown; runId?: unknown } | null | undefined,
  id: string,
  scope: RequestWorkspaceScope,
): boolean {
  return Boolean(outcome && outcome.id === id && outcome.runId === id && outcome.orgId === scope.orgId)
}

// The scoped run projection is not an immutable environment-bound proof read.
// Keep negative/review signals, but never promote projected flags to durable verification.
export function presentRunOutcomeProjection(outcome: BusinessOutcomeDto): BusinessOutcomeDto {
  const isVerified = (value?: string) => value?.trim().toLowerCase() === "verified"
  const { sections, status, lifecycleState, lifecycleStatesReached } = outcome
  const verification = sections?.verification
  const positiveFlag = verification?.verified === true || isVerified(verification?.confidence)
  const positiveStatus = isVerified(status)
  const positiveLifecycle = isVerified(lifecycleState)
  const positiveHistory = lifecycleStatesReached?.some(isVerified)
  if (!positiveFlag && !positiveStatus && !positiveLifecycle && !positiveHistory) return outcome

  return {
    ...outcome,
    status: positiveStatus ? undefined : status,
    lifecycleState: positiveLifecycle ? undefined : lifecycleState,
    lifecycleStatesReached: positiveHistory
      ? lifecycleStatesReached?.filter((state) => !isVerified(state))
      : lifecycleStatesReached,
    sections: positiveFlag && verification ? {
      ...sections,
      verification: {
        confidence: verification.confidence === "accepted_unproven" ? "accepted_unproven" : "unverified",
        verified: false,
        reviewState: verification.reviewState,
        checkFailed: verification.checkFailed,
        nextActions: verification.nextActions,
      },
    } : sections,
  }
}

/** Copy only the scoped snapshot already shown, never fetch a second projection. */
export function formatRunOutcomeProjection(outcome: BusinessOutcomeDto): string | null {
  if (presentRunOutcomeProjection(outcome) !== outcome) return null
  return [
    "# What the run reported",
    "",
    "This is the run's own summary, not independent proof of the result.",
    "",
    ...[outcome.title ? `Title: ${outcome.title}` : "", outcome.status ? `Status: ${plainLabel(outcome.status)}` : "", outcome.sections?.summary ?? ""].filter(Boolean),
  ].join("\n")
}

/** A completed workflow can precede its independent measurement. Watch only a
 * bounded tail after observing a transition, and cancel on scope change. */
export function followRunOutcomeTransition(
  previous: string | undefined,
  current: string | undefined,
  isCurrent: () => boolean,
  revalidate: () => void,
): (() => void) | undefined {
  if (!previous || !current || previous === current || !isCurrent()) return
  const refresh = () => { if (isCurrent()) revalidate() }
  refresh()
  if (!runDetailRefreshInterval(previous) ||
      !["completed", "partial_success", "verification_inconclusive"].includes(current)) return
  const timers = [4000, 15000].map((delay) => setTimeout(refresh, delay))
  return () => timers.forEach(clearTimeout)
}

export interface DurableEffect {
  outcomeId: string
  receiptId: string
  verifiedAt: string
  result: "success" | "failure"
}

// This is an independent envelope, never a transformation of the workflow projection.
export function scopedDurableEffects(
  raw: unknown,
  run: { id?: unknown; environment?: unknown; environmentId?: unknown } | null | undefined,
  id: string,
  scope: RequestWorkspaceScope,
): DurableEffect[] {
  const uuid = (value: unknown): value is string => typeof value === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(value)
  if (!runMatchesWorkspace(run, id, scope) || !uuid(run?.environmentId) ||
      !raw || typeof raw !== "object") return []
  const envelope = raw as Record<string, unknown>
  if (envelope.orgId !== scope.orgId || envelope.environmentId !== run.environmentId ||
      envelope.runId !== id || !Array.isArray(envelope.effects) ||
      envelope.effects.length === 0 || envelope.effects.length > 20) return []
  const effects: DurableEffect[] = []
  const seen = new Set<string>()
  for (const effect of envelope.effects) {
    if (!effect || typeof effect !== "object" || !uuid(effect.outcomeId) || !uuid(effect.receiptId) ||
        (effect.result !== "success" && effect.result !== "failure") ||
        typeof effect.verifiedAt !== "string" || !/(Z|[+-]\d{2}:\d{2})$/.test(effect.verifiedAt) ||
        !Number.isFinite(Date.parse(effect.verifiedAt)) || seen.has(effect.outcomeId)) return []
    seen.add(effect.outcomeId)
    effects.push({ outcomeId: effect.outcomeId, receiptId: effect.receiptId,
      verifiedAt: effect.verifiedAt, result: effect.result })
  }
  return effects
}
