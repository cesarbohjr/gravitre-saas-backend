import type { BusinessMetricValue, ObjectiveProgress } from "@/lib/api"
import { describeBusinessValue, formatBusinessValue, type BusinessValueDisplay } from "@/lib/dashboard/business-kpis"

/** Never substitute a rolling metric for the objective-specific result Core returned. */
export function objectiveMeasurement(progress: ObjectiveProgress | undefined, primary: BusinessMetricValue | null, failed = false): BusinessValueDisplay {
  if (!progress) return describeBusinessValue(null, {loading: !failed, failed})
  const restricted = Boolean(progress.targetWindow || progress.primaryMeasurement?.supportingMetricsAreTargetEvidence === false || progress.measurementScope === "workspace_aggregate_not_audience")
  const status = progress.currentStatus
  const current = progress.current
  if (status === "not_started") return {value: "Not started", hint: "The confirmed target window has not begun.", state: "not_verified"}
  if (status !== "verified" || typeof current !== "number" || !Number.isFinite(current)) {
    if (restricted) return {value: "Unknown", hint: "No verified measurement for this goal yet. Other workspace numbers are context only.", state: "unknown"}
    return describeBusinessValue(primary ? {...primary, value: null, status: status === "no_verified_evidence" ? status : "insufficient_data"} : null)
  }
  const currency = progress.currentCurrency ?? (restricted ? null : primary?.currency)
  if (!restricted && primary?.value === current && primary?.status === "verified") return describeBusinessValue(primary)
  return {value: formatBusinessValue(current, primary?.unit, currency), hint: restricted ? "Verified for this objective scope only." : "Verified by Core.", state:"verified"}
}

export function objectiveScopeLabel(progress: ObjectiveProgress, rolling: string): string {
  return progress.targetWindow ? `${progress.targetWindow.start} – ${progress.targetWindow.end} (UTC)` : rolling
}

export function researchRequiresReview(progress: ObjectiveProgress): boolean {
  const status = progress.researchLifecycle?.status
  return Boolean(status && (progress.status === "draft" || ["research_refresh_required","awaiting_target_confirmation","target_window_elapsed","confirmation_inconsistent","window_closed_review_required","window_closed_target_met","window_closed_prior_verified_target_met","verified_target_met"].includes(status)))
}
