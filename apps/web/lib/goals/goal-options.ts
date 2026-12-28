/**
 * Core's read-only answer to a stated goal (`POST /api/goals/objectives/plan`), read for people.
 * Anything Core did not send stays unknown; nothing here ranks, scores or fills a gap.
 */
import { formatVendorLabel } from "@/lib/connectors"

export type GoalOption = {
  playKey: string
  name: string
  why: string | null
  movesMain: boolean
  ready: boolean
  systems: string[]
  needsApproval: boolean
  /** How long after an action Core re-reads the source, in hours, when Core says. */
  checkedAfterHours: number | null
  history: string
}

export type GoalOptions =
  | { kind: "clarify"; question: string }
  | { kind: "ready"; measure: string; counts: string; target: string | null; relative: string | null; baseline: string; options: GoalOption[]; unavailable: string[] }

const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {})
const list = (v: unknown): Record<string, unknown>[] => (Array.isArray(v) ? v.map(obj) : [])
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null)
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null)

const amount = (value: number, unit: unknown) =>
  unit === "percent" ? `${value}%` : unit === "minutes" || unit === "days" || unit === "hours" ? `${value} ${unit}` : String(value)

function historyOf(candidate: Record<string, unknown>): string {
  const decided = num(candidate.decidedSamples)
  const rate = num(candidate.observedWinRate)
  if (decided === null || decided < 1 || rate === null) return "No confirmed results from this option yet."
  return `${Math.round(rate * 100)}% of ${decided} confirmed ${decided === 1 ? "result" : "results"} here met the goal. That is history, not a forecast.`
}

export function readGoalOptions(brief: Record<string, unknown>): GoalOptions {
  const contract = obj(brief.contract)
  const plan = obj(brief.plan)
  const measure = str(contract.metricLabel)
  if (!measure || !Array.isArray(plan.steps)) {
    return { kind: "clarify", question: str(contract.question) ?? str(brief.summary) ?? "Name one business result and how much you want to change it." }
  }
  const target = obj(contract.target)
  const requested = num(target.requested)
  const value = num(target.value)
  const baseline = obj(contract.baseline)
  const candidates = new Map(list(obj(plan.strategyComparison).candidates).map((c) => [str(c.playKey), c]))
  return {
    kind: "ready",
    measure,
    counts: str(contract.definition) ?? measure,
    target: target.relative === true && requested !== null
      ? `A ${requested}% change from your starting point`
      : value !== null ? amount(value, contract.unit) : null,
    // Set only when it's large enough that a level may have been meant ("95% in SLA").
    relative: target.relative === true && requested !== null && requested >= 50 ? `${requested}%` : null,
    baseline: num(baseline.value) !== null
      ? `Starting point: ${amount(num(baseline.value) ?? 0, contract.unit)}`
      : `No confirmed starting point yet. ${str(baseline.reason) ? "Gravitre needs confirmed results from your systems first." : ""}`.trim(),
    options: list(plan.steps).flatMap((step) => {
      const playKey = str(step.playKey)
      const name = str(step.name)
      if (!playKey || !name) return []
      const vendors = Object.values(obj(step.capabilityVendors)).flatMap((v) => str(v) ?? [])
      const hours = list(step.measurement).flatMap((m) => num(m.afterHours) ?? [])
      return [{
        playKey,
        name,
        why: str(step.why),
        movesMain: step.movesPrimary === true,
        ready: step.status === "ready",
        systems: Array.from(new Set(vendors)).map(formatVendorLabel),
        needsApproval: list(step.approvals).some((a) => a.approval === "always"),
        checkedAfterHours: hours.length ? Math.min(...hours) : null,
        history: historyOf(candidates.get(playKey) ?? {}),
      }]
    }),
    unavailable: list(obj(brief.feasibility).constraints).flatMap((c) => (c.kind === "connect" ? str(c.message) ?? [] : [])),
  }
}
