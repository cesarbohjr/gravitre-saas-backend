/**
 * Goal measurement states (Core 3974b89fe, consumer example 907b6b3c1 in
 * docs/delivery/goal-progress-read-contract.md). Three separate states, never added together:
 *   - credited: Core's verified totals (`attributedToObjective`), shown elsewhere;
 *   - still being confirmed: `measurementsAwaitingVerification` (the precise pending number);
 *   - closed without credit: `measurementsClosedWithoutCredit`, final, never "still being confirmed".
 * An older Core sends neither new field. Then only the per-action rollup `actionsAwaitingVerification`
 * exists, so pending is said per action and closed-without-credit is unknown (not zero).
 */
import type { ObjectiveProgress } from "@/lib/api"

export type MeasurementStatus = {
  /** "measurement" when Core sent the per-measurement count; "action" for an older response. */
  pendingUnit: "measurement" | "action"
  pending: number
  /** `null`: an older Core that doesn't report it. Unknown, not zero. */
  closedWithoutCredit: number | null
}

type Counts = Partial<Pick<ObjectiveProgress, "actionsAwaitingVerification" | "measurementsAwaitingVerification" | "measurementsClosedWithoutCredit">>

const count = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? Math.floor(v) : null)

export function measurementStatus(p: Counts): MeasurementStatus {
  const measured = count(p.measurementsAwaitingVerification)
  const closed = count(p.measurementsClosedWithoutCredit)
  if (measured !== null) return { pendingUnit: "measurement", pending: measured, closedWithoutCredit: closed }
  return { pendingUnit: "action", pending: count(p.actionsAwaitingVerification) ?? 0, closedWithoutCredit: closed }
}

/** A measurement is a result to the person reading it. */
export const countOf = (n: number, unit: "measurement" | "action") => `${n} ${unit === "measurement" ? "result" : "action"}${n === 1 ? "" : "s"}`

/** "1 result still being confirmed" (or, from an older Core, "2 actions still being confirmed"). Null when none. */
export function pendingLine(s: MeasurementStatus): string | null {
  return s.pending > 0 ? `${countOf(s.pending, s.pendingUnit)} still being confirmed` : null
}

/** "2 results closed, not counted". Final: these will not be confirmed later. Null when none or unknown. */
export function closedLine(s: MeasurementStatus): string | null {
  return s.closedWithoutCredit && s.closedWithoutCredit > 0 ? `${countOf(s.closedWithoutCredit, "measurement")} closed, not counted` : null
}
