import type { BusinessMetricValue, ObjectiveProgress } from "@/lib/api"
import { describeBusinessValue, formatBusinessValue, type BusinessValueDisplay } from "@/lib/dashboard/business-kpis"

/** Said wherever a verified number is missing: missing is never zero. */
export const NOT_VERIFIED = "Not yet verified"

/** Never substitute a rolling metric for the objective-specific result Core returned. */
export function objectiveMeasurement(progress: ObjectiveProgress | undefined, primary: BusinessMetricValue | null, failed = false): BusinessValueDisplay {
  if (!progress) return describeBusinessValue(null, {loading: !failed, failed})
  const restricted = Boolean(progress.targetWindow || progress.primaryMeasurement?.supportingMetricsAreTargetEvidence === false || progress.measurementScope === "workspace_aggregate_not_audience")
  const status = progress.currentStatus
  const current = progress.current
  if (status === "not_started") return {value: "Not started", hint: "Counting starts when the goal’s dates begin.", state: "not_verified"}
  if (status !== "verified" || typeof current !== "number" || !Number.isFinite(current)) {
    if (restricted) return {value: NOT_VERIFIED, hint: "", state: "unknown"}
    return {...describeBusinessValue(primary ? {...primary, value: null, status: status === "no_verified_evidence" ? status : "insufficient_data"} : null), value: NOT_VERIFIED}
  }
  const currency = progress.currentCurrency ?? (restricted ? null : primary?.currency)
  if (!restricted && primary?.value === current && primary?.status === "verified") return describeBusinessValue(primary)
  return {value: formatBusinessValue(current, primary?.unit, currency), hint: "", state:"verified"}
}

export function objectiveScopeLabel(progress: ObjectiveProgress, rolling: string): string {
  return progress.targetWindow ? windowRange(progress.targetWindow.start, progress.targetWindow.end) : rolling
}

/** "Dec 28 to Dec 31", with the year when it isn't this one. The stored days are UTC calendar days. */
export function windowRange(start: string, end: string, now: Date = new Date()): string {
  const day = (value: string, year: boolean) => {
    const date = new Date(`${value.slice(0, 10)}T00:00:00Z`)
    if (Number.isNaN(date.getTime())) return value
    return date.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC", ...(year ? { year: "numeric" } : {}) })
  }
  const [from, to] = [start.slice(0, 4), end.slice(0, 4)]
  return `${day(start, from !== to)} to ${day(end, from !== to || to !== String(now.getUTCFullYear()))}`
}

export function researchRequiresReview(progress: ObjectiveProgress): boolean {
  const status = progress.researchLifecycle?.status
  return Boolean(status && (progress.status === "draft" || ["research_refresh_required","awaiting_target_confirmation","target_window_elapsed","confirmation_inconsistent","window_closed_review_required","window_closed_target_met","window_closed_prior_verified_target_met","verified_target_met"].includes(status)))
}
