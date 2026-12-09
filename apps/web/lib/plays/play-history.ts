/**
 * A Play's own result history, read from Core's Play outcomes (`GET /api/plays/{key}/outcomes`).
 *
 * This is Play history, never a goal's progress: a goal counts only what Core attributes to it
 * (CR-3 `linkedRecords`). Only a verified success carries a value. A verified failure, an actioned
 * result still waiting for its source system, and an inconclusive window carry none, and none of
 * them is shown as "no change".
 */
import { formatBusinessValue } from "@/lib/dashboard/business-kpis"

export type PlayHistoryState =
  | "verified_success"
  | "verified_failure"
  | "awaiting_verification"
  | "inconclusive"
  | "not_verified"

/** Core's `verification_state` values (see `play_outcome_measurement`). Anything else is not verified. */
const STATE: Record<string, PlayHistoryState> = {
  "VERIFIED SUCCESS": "verified_success",
  "VERIFIED FAILURE": "verified_failure",
  ACTIONED: "awaiting_verification",
  INCONCLUSIVE: "inconclusive",
}

export const PLAY_HISTORY_BADGE: Record<PlayHistoryState, string> = {
  verified_success: "Verified success",
  verified_failure: "Verified · unsuccessful",
  awaiting_verification: "Awaiting verification",
  inconclusive: "Inconclusive",
  not_verified: "Not verified",
}

const NOTE: Record<Exclude<PlayHistoryState, "verified_success">, string> = {
  verified_failure: "The source system confirmed it didn't succeed. It carries no measurement.",
  awaiting_verification: "Actioned. Waiting for the source system to confirm a result.",
  inconclusive: "The measurement window closed without decisive evidence. Not counted.",
  not_verified: "Not counted until the source system verifies it.",
}

export type PlayHistoryEntry = {
  id: string
  state: PlayHistoryState
  badge: string
  metric: string
  /** Only a verified success with a measured, finite delta has a value. */
  value: string | null
  note: string
  at: string | null
}

function rec(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {}
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null
}

function metricLabel(key: string | null): string {
  if (!key) return "Business result"
  const words = key.replaceAll("_", " ").trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** One Core outcome row as a history entry, or null when it has no id. */
export function playHistoryEntry(row: unknown): PlayHistoryEntry | null {
  const r = rec(row)
  const id = text(r.id)
  if (!id) return null
  const meta = rec(r.metadata)
  const state = STATE[text(meta.verification_state) ?? ""] ?? "not_verified"
  const at = text(r.measured_at) ?? text(r.created_at)
  const base = { id, state, badge: PLAY_HISTORY_BADGE[state], metric: metricLabel(text(meta.metric_key)), at }
  if (state !== "verified_success") return { ...base, value: null, note: NOTE[state] }
  const delta = meta.delta_value
  if (typeof delta !== "number" || !Number.isFinite(delta)) {
    return { ...base, value: null, note: "Verified, without a measured value." }
  }
  const currency = text(meta.currency)
  const unit = text(meta.unit) ?? (currency ? "currency" : null)
  const formatted = formatBusinessValue(delta, unit, currency)
  return { ...base, value: delta > 0 ? `+${formatted}` : formatted, note: "Verified change in the source system." }
}

/** The most recent entries first; rows without an id are dropped. */
export function playHistory(rows: unknown, limit = 3): PlayHistoryEntry[] {
  if (!Array.isArray(rows)) return []
  return rows
    .map(playHistoryEntry)
    .filter((entry): entry is PlayHistoryEntry => entry !== null)
    .sort((a, b) => (b.at ?? "").localeCompare(a.at ?? ""))
    .slice(0, limit)
}
