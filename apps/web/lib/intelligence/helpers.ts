/** Shared formatters for Intelligence Visibility Layer — no secrets, no chain-of-thought. */

import { humanizePlainEnglish } from "@/lib/plain-english"
import { STATUS } from "@/lib/design-system"

export type ConfidenceBand = "high" | "medium" | "low" | "insufficient"

export function confidenceBand(score: number | null | undefined): ConfidenceBand {
  if (score == null || Number.isNaN(score)) return "insufficient"
  if (score >= 0.75) return "high"
  if (score >= 0.5) return "medium"
  return "low"
}

export function confidenceBandLabel(band: ConfidenceBand): string {
  switch (band) {
    case "high":
      return "High confidence"
    case "medium":
      return "Moderate confidence"
    case "low":
      return "Low confidence"
    default:
      return "Not enough data yet"
  }
}

export function confidenceBandClass(band: ConfidenceBand): string {
  switch (band) {
    case "high":
      return STATUS.verified
    case "medium":
      return STATUS.pending
    case "low":
      return STATUS.failed
    default:
      return STATUS.idle
  }
}

export function formatMetric(value: number | null | undefined, suffix = ""): string {
  if (value == null || Number.isNaN(value)) return "—"
  return `${value}${suffix}`
}

export function formatPercent(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—"
  return `${Math.round(value * 100)}%`
}

export function formatScore(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—"
  return value.toFixed(2)
}

export function readNumber(value: unknown, fallback?: number): number
export function readNumber(value: unknown, fallback: null): number | null
export function readNumber(value: unknown, fallback: number | null = 0): number | null {
  // Number(null) is 0, and the server sends null for a count it couldn't read.
  if (value == null) return fallback
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : fallback
}

/** The server's names for what forecasts are made from. */
export const FORECAST_SOURCES = ["forecasts", "workflow alerts", "suggested improvements"]

/** Which of these the server couldn't read, so an empty list isn't shown as none. */
export function notRead(
  context: { snapshot?: { unavailable?: string[] | null } | null } | null | undefined,
  names: string[],
): string[] {
  return names.filter((name) => context?.snapshot?.unavailable?.includes(name))
}

export function readString(value: unknown, fallback = ""): string {
  if (value == null) return fallback
  return String(value)
}

/** Customer-safe timestamp — never invent a date when the source is missing. */
export function formatDateTimeHuman(value: unknown): string {
  if (!value || typeof value !== "string") return "—"
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return "—"
  return parsed.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
}

/** Plain-English sentence from promotion audit decision_reasoning — never raw JSON. */
export function plainDecisionReasoning(value: unknown): string {
  return humanizePlainEnglish(
    value,
    "No reasoning recorded for this memory yet.",
  )
}

export function modelStatusChipClass(status: string): string {
  const normalized = status.toUpperCase()
  if (normalized === "TRAINED" || normalized === "READY") {
    return STATUS.verified
  }
  if (normalized === "HEURISTIC" || normalized === "DATA_GATE" || normalized === "PLANNED") {
    return STATUS.pending
  }
  return STATUS.idle
}

export function agentStatusBadgeClass(status: string): string {
  switch (status) {
    case "active":
      return STATUS.verified
    case "degraded":
    case "error":
      return STATUS.failed
    case "inactive":
    case "limited":
      return STATUS.idle
    default:
      return STATUS.running
  }
}

export const DEPARTMENTS = [
  "marketing",
  "sales",
  "support",
  "operations",
  "finance",
  "hr",
  "engineering",
] as const

export type IntelligencePeriod = 7 | 30 | 90

export function periodLabel(days: IntelligencePeriod): string {
  return `${days}d`
}
