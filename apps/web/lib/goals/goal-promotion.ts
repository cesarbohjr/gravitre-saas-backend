/**
 * CR-1: make a legacy draft Goal measurable in place (Core keeps its ID and history).
 *
 * - `resolve` is a read-only preview any member may call. Passing metric, target and period
 *   previews exactly what `promote` will check.
 * - `promote` is owner/admin only, takes the Goal's `updatedAt` as it was reviewed, never starts a
 *   run, and is replay-safe for the same inputs (Core fingerprints them; there is no
 *   Idempotency-Key). An unknown outcome is settled by calling `resolve` again, never by assuming.
 */
import { plainLabel } from "@/lib/display-names"
import { classifyWriteFailure } from "@/lib/write-outcome"
import { ApiRequestError, type ObjectivePeriod, type ObjectivePromotionRequest, type ObjectiveResolution } from "@/lib/api"

export const PROMOTION_PERIODS: { id: ObjectivePeriod; label: string }[] = [
  { id: "week", label: "Last 7 days" },
  { id: "month", label: "Last 30 days" },
  { id: "quarter", label: "Last 90 days" },
  { id: "year", label: "Last 365 days" },
]

export type PromotionInputs = { metricKey: string; target: number | null; period: ObjectivePeriod }

export type PromotionPreview =
  | {
      kind: "ready"
      metricKey: string
      metricLabel: string
      unit: string | null
      /** Core's absolute target, or null when it isn't absolute yet (relative, or none given). */
      target: number | null
      period: ObjectivePeriod
      /** Core read the target as relative ("20% more"): Core needs an absolute number. */
      relative: boolean
      alternatives: { metricKey: string; label: string }[]
      steps: string[]
      summary: string | null
    }
  | { kind: "clarify"; question: string; alternatives: { metricKey: string; label: string }[] }
  /** Already measurable: nothing to promote. */
  | { kind: "resolved" }

const obj = (v: unknown): Record<string, unknown> | null => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null)
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null)
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null)
const isPeriod = (v: unknown): v is ObjectivePeriod => v === "week" || v === "month" || v === "quarter" || v === "year"

function alternativesOf(contract: Record<string, unknown> | null): { metricKey: string; label: string }[] {
  const list = Array.isArray(contract?.alternatives) ? contract.alternatives : Array.isArray(contract?.candidates) ? contract.candidates : []
  return list.flatMap((c) => {
    const o = obj(c)
    const key = str(o?.metricKey)
    return key ? [{ metricKey: key, label: str(o?.label) ?? plainLabel(key) }] : []
  })
}

/** Core's resolve answer, read without guessing: anything missing stays missing. */
export function readPreview(resolution: ObjectiveResolution): PromotionPreview {
  if (resolution.status === "resolved") return { kind: "resolved" }
  const brief = obj(resolution.brief)
  const contract = obj(brief?.contract)
  const summary = str(brief?.summary) ?? str((resolution as { summary?: unknown }).summary)
  const metricKey = str(contract?.metricKey)
  const plan = obj(brief?.plan)
  if (resolution.status === "clarification_required" || !metricKey || !plan) {
    return { kind: "clarify", question: str(contract?.question) ?? summary ?? "Gravitre needs more detail before it can measure this goal.", alternatives: alternativesOf(contract) }
  }
  const target = obj(contract?.target)
  const period = isPeriod(target?.period) ? target.period : "month"
  const relative = Boolean(target?.relative)
  const steps = (Array.isArray(plan.steps) ? plan.steps : []).flatMap((s) => {
    const name = str(obj(s)?.name)
    return name ? [name] : []
  })
  return {
    kind: "ready",
    metricKey,
    metricLabel: str(contract?.metricLabel) ?? plainLabel(metricKey),
    unit: str(contract?.unit),
    target: relative ? null : num(target?.value),
    period,
    relative,
    alternatives: alternativesOf(contract),
    steps,
    summary,
  }
}

/** The preview matches the inputs exactly, so confirming promotes what the person reviewed. */
export function previewMatches(preview: PromotionPreview | null, inputs: PromotionInputs): boolean {
  return (
    preview?.kind === "ready" &&
    !preview.relative &&
    preview.metricKey === inputs.metricKey &&
    preview.period === inputs.period &&
    inputs.target !== null &&
    preview.target === inputs.target
  )
}

/** The promote body, or null when it would be refused (no target, not finite, no reviewed time). */
export function promotionRequest(updatedAt: string | null | undefined, inputs: PromotionInputs): ObjectivePromotionRequest | null {
  if (!updatedAt || Number.isNaN(Date.parse(updatedAt))) return null
  if (inputs.target === null || !Number.isFinite(inputs.target)) return null
  // Core requires a timezone-aware time. A bare timestamp from Postgres is UTC.
  const expectedUpdatedAt = /(Z|[+-]\d{2}:?\d{2})$/i.test(updatedAt) ? updatedAt : `${updatedAt}Z`
  return { expectedUpdatedAt, metricKey: inputs.metricKey, target: inputs.target, period: inputs.period, confirmed: true }
}

export type PromotionFailure =
  | { kind: "unknown" } // may have reached Core: settle with resolve
  | { kind: "stale"; message: string } // 409: the goal changed or isn't a draft any more
  | { kind: "refused"; message: string } // 403, 404, 422, or never sent

export function promotionFailure(err: unknown): PromotionFailure {
  if (err instanceof ApiRequestError) {
    if (err.status >= 500 || err.status === 408) return { kind: "unknown" }
    if (err.status === 409)
      return { kind: "stale", message: "This goal changed since you opened it, or it's no longer a draft. Reload it and review again." }
    if (err.status === 403) return { kind: "refused", message: "Only owners and admins can make a goal measurable." }
    if (err.status === 404) return { kind: "refused", message: "This goal isn't in the current workspace. Nothing was changed." }
    if (err.status === 422) return { kind: "refused", message: err.message || "Gravitre can't measure this. Pick another measure or target and preview again." }
  }
  if (err instanceof TypeError || (err instanceof DOMException && err.name === "AbortError")) return { kind: "unknown" }
  // Timeouts, an answer withheld after a workspace switch, and errors without a status may have
  // reached Core: only a request stopped before sending, or Core's own refusal, changed nothing.
  const failure = classifyWriteFailure(err)
  if (failure.kind === "not_sent") return { kind: "refused", message: "Nothing was sent, because your workspace or environment changed." }
  if (failure.kind !== "refused") return { kind: "unknown" }
  return { kind: "refused", message: failure.detail ? `${failure.detail.replace(/[.\s]+$/, "")}. Nothing was changed.` : "Nothing was changed." }
}
