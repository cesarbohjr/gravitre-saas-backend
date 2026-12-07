/**
 * Presentation for Core's objective brief and execution responses.
 * Labels only: every state shown here comes from a Core field. Nothing is
 * inferred as approved, run or achieved on the client.
 */
import type { ObjectiveBrief, ObjectiveExecutionStep, ObjectivePlanStep } from "@/lib/api"
import { formatBusinessValue, humanizeMetricKey, readableReason } from "@/lib/dashboard/business-kpis"

export const OBJECTIVE_PERIOD_WINDOW: Record<string, string> = {
  week: "last 7 days",
  month: "last 30 days",
  quarter: "last 90 days",
  year: "last 365 days",
}

export const STEP_READINESS: Record<string, string> = {
  ready: "Connections ready",
  degraded: "Can run with limits",
  blocked: "Blocked until set up",
}

const VERDICT: Record<string, { label: string; tone: "ok" | "warn" | "stop" }> = {
  achievable_plan: { label: "A plan can move this number", tone: "ok" },
  partial: { label: "Only supporting steps are possible today", tone: "warn" },
  blocked: { label: "Nothing can move this number yet", tone: "stop" },
}

export function verdictPresentation(verdict: string | null | undefined) {
  return VERDICT[String(verdict ?? "")] ?? { label: "Feasibility not reported", tone: "warn" as const }
}

/** Order Core's steps for display: steps that move the main number first, then by readiness. Never drops a step. */
export function rankSteps(steps: ObjectivePlanStep[]): ObjectivePlanStep[] {
  const readiness: Record<string, number> = { ready: 0, degraded: 1, blocked: 2 }
  return steps
    .map((step, index) => ({ step, index }))
    .sort(
      (a, b) =>
        Number(b.step.movesPrimary) - Number(a.step.movesPrimary) ||
        (readiness[a.step.status] ?? 3) - (readiness[b.step.status] ?? 3) ||
        a.index - b.index,
    )
    .map(({ step }) => step)
}

export function approvalSummary(step: ObjectivePlanStep): string {
  const always = step.approvals.filter((a) => a.approval === "always").length
  const policy = step.approvals.length - always
  if (step.approvals.length === 0) return "No writes to your systems"
  const parts: string[] = []
  if (always) parts.push(`${always} ${always === 1 ? "write always asks" : "writes always ask"} you first`)
  if (policy) parts.push(`${policy} follow${policy === 1 ? "s" : ""} your approval policy`)
  return parts.join(" · ")
}

function fmt(value: number | null | undefined, unit: string | undefined): string | null {
  return typeof value === "number" && Number.isFinite(value) ? formatBusinessValue(value, unit) : null
}

export type ObjectiveFacts = {
  metric: string
  window: string
  baseline: string
  baselineNote: string | null
  target: string
  gap: string
}

/** What is known, and what is not, about the number this objective moves. Unknowns stay unknown. */
export function objectiveFacts(brief: ObjectiveBrief): ObjectiveFacts | null {
  const c = brief.contract
  if (c.status === "needs_metric" || !c.metricKey) return null
  const period = c.target?.period ?? "month"
  const baseline = fmt(c.baseline?.value, c.unit)
  return {
    metric: c.metricLabel || humanizeMetricKey(c.metricKey),
    window: OBJECTIVE_PERIOD_WINDOW[period] ?? period,
    baseline: baseline ?? "Unknown",
    baselineNote:
      baseline === null
        ? readableReason(c.baseline?.reason) || "No verified results yet, so the starting point is unknown."
        : `${c.baseline?.verifiedResultCount ?? 0} verified results`,
    target: fmt(c.target?.value, c.unit) ?? "Not set",
    gap: fmt(c.gap, c.unit) ?? "Unknown",
  }
}

export type ExecutionStepView = { label: string; detail: string | null; tone: "ok" | "wait" | "stop" }

function reasonText(reason: unknown): string | null {
  if (typeof reason === "string") return reason
  if (reason && typeof reason === "object" && typeof (reason as { message?: unknown }).message === "string") {
    return (reason as { message: string }).message
  }
  return null
}

/**
 * One execute result per step. "Started" means Core created a Play run, not that
 * anything was written or achieved; writes still pause for approval.
 */
export function executionStepView(step: ObjectiveExecutionStep): ExecutionStepView {
  switch (step.state) {
    case "started": {
      const status = String(step.runStatus ?? "").toLowerCase()
      if (status.includes("approval")) return { label: "Started, waiting for your approval", detail: null, tone: "wait" }
      return { label: "Run started", detail: step.runStatus ? `Run status: ${step.runStatus}` : null, tone: "wait" }
    }
    case "not_started":
      return { label: "Did not start", detail: reasonText(step.reason), tone: "stop" }
    case "needs_setup":
      return { label: "Not started: the Play is not installed", detail: null, tone: "stop" }
    case "needs_action_mode":
      return { label: "Not started: the Play is not allowed to act", detail: "Set it to act with approval or within policy.", tone: "stop" }
    default:
      return { label: `Not started (${step.state})`, detail: reasonText(step.reason), tone: "stop" }
  }
}

/**
 * The workspace a preview was made in must still be selected when it is saved.
 * Another tab can switch workspace without reloading this one.
 */
export function workspaceChanged(pinnedOrgId: string | null, currentOrgId: string | null): boolean {
  return Boolean(pinnedOrgId) && pinnedOrgId !== currentOrgId
}

const PERIODS = ["week", "month", "quarter", "year"] as const
export type ObjectivePrefill = { statement: string; target: string; period: (typeof PERIODS)[number] | null }

/** Link into the canonical objective flow (`/objectives/new`) with what the person already typed. Saves nothing. */
export function objectiveHandoffHref(input: { statement: string; target?: number | null }): string {
  const q = new URLSearchParams()
  q.set("statement", input.statement.trim().slice(0, 500))
  if (typeof input.target === "number" && Number.isFinite(input.target)) q.set("target", String(input.target))
  return `/objectives/new?${q.toString()}`
}

/** Read a handoff link. Anything malformed is dropped rather than guessed. */
export function objectivePrefill(search: string): ObjectivePrefill {
  const q = new URLSearchParams(search)
  const statement = (q.get("statement") ?? "").trim().slice(0, 500)
  const rawTarget = (q.get("target") ?? "").trim()
  const target = rawTarget && Number.isFinite(Number(rawTarget)) ? rawTarget : ""
  const period = q.get("period")
  return { statement, target, period: (PERIODS as readonly string[]).includes(period ?? "") ? (period as ObjectivePrefill["period"]) : null }
}
