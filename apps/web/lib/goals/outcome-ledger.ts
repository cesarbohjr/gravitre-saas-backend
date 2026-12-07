/**
 * The Outcome Ledger for one Goal (Core objective), built only from Core records:
 *
 * - Play business results (`GET /api/plays/{key}/outcomes`, Core `play_business_result/v1`) whose
 *   `metadata.objective_id` is this Goal. Their `verification_state` decides what each entry claims.
 * - The CR-3 `activity` block of the progress response, when Core serves it: runs and approvals.
 *
 * Nothing is inferred. A finished run is never a result; an action is never progress until the
 * source system re-read it; a value is shown only on a verified result.
 */
import type { ObjectiveProgress } from "@/lib/api"
import { formatVendorLabel } from "@/lib/connectors"
import { formatBusinessValue, humanizeMetricKey } from "@/lib/dashboard/business-kpis"
import type { ObjectiveActivity } from "@/lib/objectives/objective-activity"

/**
 * - verified: re-read in the source system and the metric moved.
 * - no_change: re-read, and it did not move (Core VERIFIED FAILURE).
 * - awaiting: done, not re-read yet. Not progress.
 * - inconclusive: the source system could not confirm it either way.
 * - approval: waiting on a person's decision.
 * - run_finished: steps ran. Not a result.
 * - failed: the run failed. Gravitre does not retry it on its own.
 * - in_progress: queued or running.
 */
export type LedgerKind = "verified" | "no_change" | "awaiting" | "inconclusive" | "approval" | "run_finished" | "failed" | "in_progress"

export type LedgerEntry = {
  id: string
  kind: LedgerKind
  /** ISO time the entry happened, or null when Core did not record one. */
  at: string | null
  title: string
  detail: string
  playKey: string | null
  /** Signed change on the metric. Only ever set on a verified result. */
  delta: number | null
  metricKey: string | null
  unit: string | null
  currency: string | null
  href: string | null
  /** An https link to the record in the source system, when Core sends one. */
  sourceUrl?: string | null
}

export const KIND_LABEL: Record<LedgerKind, string> = {
  verified: "Verified",
  no_change: "Verified · no change",
  awaiting: "Awaiting verification",
  inconclusive: "Couldn't verify",
  approval: "Waiting on your approval",
  run_finished: "Run finished · not a result",
  failed: "Failed · not retried",
  in_progress: "Running",
}

/** The filters a person can apply to the ledger, and the kinds each covers. */
export const LEDGER_FILTERS = {
  all: null,
  verified: ["verified", "no_change"],
  waiting: ["awaiting", "approval", "in_progress"],
  problems: ["failed", "inconclusive"],
} as const satisfies Record<string, readonly LedgerKind[] | null>
export type LedgerFilter = keyof typeof LEDGER_FILTERS

const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null)
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null)
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {})

export function humanize(text: string): string {
  const words = text.replace(/[_.-]+/g, " ").trim().toLowerCase()
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : ""
}

function stateKind(state: string): LedgerKind | null {
  switch (state.toUpperCase()) {
    case "VERIFIED SUCCESS":
      return "verified"
    case "VERIFIED FAILURE":
      return "no_change"
    case "ACTIONED":
    case "PENDING VERIFICATION":
      return "awaiting"
    case "INCONCLUSIVE":
      return "inconclusive"
    default:
      // RECOMMENDED and unknown states are not ledger events.
      return null
  }
}

function sourceSystem(meta: Record<string, unknown>): string | null {
  const refs = Array.isArray(meta.source_records) ? meta.source_records : []
  const system = refs.map((r) => str(obj(r).system)).find(Boolean)
  return system ? formatVendorLabel(system) : null
}

/** One Core business result as a ledger entry, or null when it isn't this Goal's or isn't an event. */
/** One Core result row as a ledger entry. `objectiveId: null` keeps rows for every goal (a Play's own history). */
export function entryFromResult(row: Record<string, unknown>, objectiveId: string | null, playNames: Record<string, string>): LedgerEntry | null {
  const meta = obj(row.metadata)
  if (objectiveId !== null && str(meta.objective_id) !== objectiveId) return null
  const id = str(row.id)
  const kind = stateKind(str(meta.verification_state) ?? "")
  if (!id || !kind) return null
  const playKey = str(meta.play_key)
  const playName = (playKey && playNames[playKey]) || (playKey ? humanize(playKey) : "A Play")
  const system = sourceSystem(meta)
  const metricKey = str(meta.metric_key)
  const delta = kind === "verified" ? num(meta.delta_value) : null
  const detail =
    kind === "verified" || kind === "no_change"
      ? `${playName} · Re-read in ${system ?? "the source system"}`
      : kind === "awaiting"
        ? `${playName} · Counted only once ${system ?? "the source system"} confirms it`
        : `${playName} · ${system ?? "The source system"} couldn't confirm it`
  return {
    id,
    kind,
    at: str(meta.occurred_at) ?? str(row.measured_at) ?? str(row.created_at),
    title: humanize(str(meta.outcome_type) ?? "") || (metricKey ? humanizeMetricKey(metricKey) : "Result"),
    detail,
    playKey,
    delta,
    metricKey,
    // A row that names a currency but no unit is money; without this it would print as a bare number.
    unit: str(meta.unit) ?? (str(meta.currency) ? "currency" : null),
    currency: str(meta.currency),
    href: playKey ? `/plays/${encodeURIComponent(playKey)}` : null,
  }
}

function runKind(status: string): LedgerKind | null {
  switch (status) {
    case "pending_approval":
    case "awaiting_approval":
    case "awaiting_admin_approval":
      return "approval"
    case "completed":
    case "succeeded":
    case "success":
    case "verifying":
      return "run_finished"
    case "failed":
    case "error":
      return "failed"
    case "queued":
    case "pending":
    case "running":
    case "in_progress":
      return "in_progress"
    default:
      return null
  }
}

/**
 * Every ledger entry, newest first. Results come from Play outcomes; runs and approvals only from
 * CR-3 `activity` (unavailable until Core serves it, which is said, not hidden).
 */
export function buildLedger(input: {
  objectiveId: string
  results: Record<string, unknown>[]
  activity: ObjectiveActivity
  playNames: Record<string, string>
}): LedgerEntry[] {
  const seen = new Set<string>()
  const entries: LedgerEntry[] = []
  for (const row of input.results) {
    const e = entryFromResult(row, input.objectiveId, input.playNames)
    if (e && !seen.has(e.id)) {
      seen.add(e.id)
      entries.push(e)
    }
  }
  if (input.activity.state === "available") {
    const runPlay = new Map(input.activity.runs.map((r) => [r.playRunId, r.playKey]))
    // CR-3 outcomes are the same Core rows as Play results (same id): add only ones not listed yet.
    for (const o of input.activity.outcomes) {
      if (seen.has(o.outcomeId)) continue
      const kind: LedgerKind | null =
        o.verificationStatus === "verified" || o.verificationStatus === "verified_success"
          ? "verified"
          : o.verificationStatus === "awaiting_verification" || o.verificationStatus === "actioned" || o.verificationStatus === "pending"
            ? "awaiting"
            : o.verificationStatus === "failed" || o.verificationStatus === "not_verified" || o.verificationStatus === "verification_failed"
              ? "inconclusive"
              : null
      if (!kind) continue
      seen.add(o.outcomeId)
      const playKey = (o.playRunId && runPlay.get(o.playRunId)) || null
      const name = (playKey && input.playNames[playKey]) || (playKey ? humanize(playKey) : "A Play")
      entries.push({
        id: o.outcomeId,
        kind,
        at: o.verifiedAt,
        title: "Result",
        detail:
          kind === "verified"
            ? `${name} · Re-read in the source system`
            : kind === "awaiting"
              ? `${name} · Counted only once the source system confirms it`
              : `${name} · The source system couldn't confirm it`,
        playKey,
        delta: kind === "verified" ? o.value : null,
        metricKey: null,
        unit: null,
        currency: null,
        href: playKey ? `/plays/${encodeURIComponent(playKey)}` : null,
        sourceUrl: o.sourceUrl,
      })
    }
    const approvalRuns = new Set<string>()
    for (const run of input.activity.runs) {
      const kind = runKind(run.status)
      if (!kind) continue
      if (kind === "approval") approvalRuns.add(run.playRunId)
      const name = input.playNames[run.playKey] ?? humanize(run.playKey)
      entries.push({
        id: `run:${run.playRunId}`,
        kind,
        at: kind === "run_finished" || kind === "failed" ? (run.finishedAt ?? run.startedAt) : run.startedAt,
        title: name,
        detail:
          kind === "run_finished"
            ? "Steps finished. A finished run isn't a result until the source system shows the change."
            : kind === "failed"
              ? "The run failed. Gravitre doesn't retry it on its own."
              : kind === "approval"
                ? "Nothing changes in your systems until someone approves."
                : "Running now.",
        playKey: run.playKey,
        delta: null,
        metricKey: null,
        unit: null,
        currency: null,
        href: kind === "approval" ? "/approvals" : `/plays/${encodeURIComponent(run.playKey)}`,
      })
    }
    // Approvals not already represented by a waiting run.
    if (approvalRuns.size === 0) {
      for (const a of input.activity.approvals) {
        entries.push({
          id: `approval:${a.id}`,
          kind: "approval",
          at: null,
          title: a.title ?? "A decision is waiting",
          detail: "Nothing changes in your systems until someone approves.",
          playKey: null,
          delta: null,
          metricKey: null,
          unit: null,
          currency: null,
          href: "/approvals",
        })
      }
    }
  }
  return entries.sort((a, b) => (b.at ?? "").localeCompare(a.at ?? ""))
}

export function filterLedger(entries: LedgerEntry[], filter: LedgerFilter): LedgerEntry[] {
  const kinds = LEDGER_FILTERS[filter] as readonly LedgerKind[] | null
  return kinds ? entries.filter((e) => kinds.includes(e.kind)) : entries
}

export function countBy(entries: LedgerEntry[]): Record<LedgerFilter, number> {
  return {
    all: entries.length,
    verified: filterLedger(entries, "verified").length,
    waiting: filterLedger(entries, "waiting").length,
    problems: filterLedger(entries, "problems").length,
  }
}

/** The chip on a ledger entry. Only a verified result shows a value. */
export function entryBadge(e: LedgerEntry): string {
  if (e.kind === "verified" && typeof e.delta === "number") {
    const sign = e.delta > 0 ? "+" : e.delta < 0 ? "−" : ""
    return `Verified ${sign}${formatBusinessValue(Math.abs(e.delta), e.unit, e.currency)}`
  }
  return KIND_LABEL[e.kind]
}

/**
 * Whether the listed verified results add up to Core's own total for the main metric. When they
 * don't, some results aren't listed (Core reads Play results newest-first with a limit).
 */
export function ledgerComplete(entries: LedgerEntry[], progress: Pick<ObjectiveProgress, "metricKey" | "attributedToObjective">): boolean {
  const total = progress.attributedToObjective?.[progress.metricKey]
  const listed = entries.filter((e) => e.kind === "verified" && e.metricKey === progress.metricKey).reduce((sum, e) => sum + (e.delta ?? 0), 0)
  if (typeof total !== "number" || !Number.isFinite(total)) return listed === 0
  return Math.abs(total - listed) < 1e-6
}

/**
 * Which way the metric should move, read from Core's own numbers. Core computes `remaining` as
 * `target - current` for increase and `current - target` for decrease; anything else is unknown.
 */
export function directionOf(p: Pick<ObjectiveProgress, "target" | "current" | "remaining">): "increase" | "decrease" | null {
  const { target, current, remaining } = p
  if (typeof target !== "number" || typeof current !== "number" || typeof remaining !== "number") return null
  // At the target either direction fits; past it, only one does.
  if (remaining === 0) return current > target ? "increase" : current < target ? "decrease" : null
  if (Math.abs(remaining - (target - current)) < 1e-6) return "increase"
  if (Math.abs(remaining - (current - target)) < 1e-6) return "decrease"
  return null
}

/** How far toward the target the verified value is, 0–1, or null when it can't be drawn honestly. */
export function verifiedShare(p: Pick<ObjectiveProgress, "target" | "current" | "remaining">): number | null {
  if (typeof p.target !== "number" || typeof p.current !== "number" || p.target <= 0) return null
  if (p.remaining === 0) return 1
  if (directionOf(p) !== "increase") return null
  return Math.min(1, Math.max(0, p.current / p.target))
}

export type NextAction =
  | { kind: "approve"; title: string; detail: string; href: string; cta: string }
  | { kind: "problem"; title: string; detail: string; href: string; cta: string }
  | { kind: "connect"; title: string; detail: string; href: string; cta: string }
  | { kind: "start"; title: string; detail: string }
  | { kind: "wait"; title: string; detail: string }
  | { kind: "reached"; title: string; detail: string }
  | { kind: "define"; title: string; detail: string }

/** The single most useful next step, from what Core reports. Never invents work. */
export function nextAction(input: {
  progress: Pick<ObjectiveProgress, "target" | "current" | "remaining" | "plan" | "actionsAwaitingVerification">
  entries: LedgerEntry[]
  activity: ObjectiveActivity
}): NextAction {
  const { progress, entries, activity } = input
  const approvals = activity.state === "available" ? Math.max(activity.approvals.length, entries.filter((e) => e.kind === "approval").length) : 0
  if (approvals > 0)
    return {
      kind: "approve",
      title: approvals === 1 ? "1 decision is waiting on you" : `${approvals} decisions are waiting on you`,
      detail: "Each change is shown before it's made. Nothing changes until you approve.",
      href: "/approvals",
      cta: "Review decisions",
    }
  const failed = entries.find((e) => e.kind === "failed")
  if (failed)
    return {
      kind: "problem",
      title: `${failed.title} failed`,
      detail: "Gravitre doesn't retry a failed run on its own. Check what went wrong, then run it again if it's safe.",
      href: failed.href ?? "/runs",
      cta: "See what happened",
    }
  if (typeof progress.target !== "number") return { kind: "define", title: "Set a target", detail: "Without a target, Gravitre can't say how far there is to go." }
  if (progress.remaining === 0 && typeof progress.current === "number")
    return { kind: "reached", title: "The verified value has reached the target", detail: "Keep the plan running to hold it, or set a new target." }
  const blocked = progress.plan.filter((s) => s.status === "blocked")
  const runnable = progress.plan.filter((s) => s.status !== "blocked")
  if (runnable.length === 0 && blocked.length > 0)
    return {
      kind: "connect",
      title: blocked.length === 1 ? `${blocked[0].name} needs a connection` : `${blocked.length} steps need a connection`,
      detail: "Connect what the plan needs, then re-check the plan.",
      href: "/connectors",
      cta: "Open connectors",
    }
  if (progress.actionsAwaitingVerification > 0)
    return {
      kind: "wait",
      title:
        progress.actionsAwaitingVerification === 1
          ? "1 action is waiting to be verified"
          : `${progress.actionsAwaitingVerification} actions are waiting to be verified`,
      detail: "They count only once the source system shows the change. Nothing to do yet.",
    }
  return { kind: "start", title: runnable.length ? "Start the plan" : "No plan steps yet", detail: runnable.length ? "Writes still pause for your approval." : "Gravitre found no Play that can move this number with your current connections." }
}

/** "Today 09:12", "Yesterday", "Nov 3" or "Nov 3, 2025". Null time reads "Time not recorded". */
export function whenLabel(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "Time not recorded"
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return "Time not recorded"
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const diff = Math.round((day(now) - day(d)) / 86_400_000)
  if (diff === 0) return `Today ${d.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false })}`
  if (diff === 1) return "Yesterday"
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", ...(d.getFullYear() !== now.getFullYear() ? { year: "numeric" } : {}) })
}
