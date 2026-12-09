/**
 * Plays → Top recommendations. Joins what Core already says, and nothing else:
 *   - the plan of each active Core-measured Goal (objective progress: `plan[]` with `why`),
 *   - Intelligence evidence recommendations (`recommended_play_key`, advisory only),
 *   - `/api/plays` readiness and installation for the three states people need apart:
 *     connected, installed, and allowed to act.
 * No score is invented: order is "moves a goal's main number", then "supports a goal", then
 * "evidence only", and within each, closer to running first.
 *
 * Every read is made for one workspace by the caller; nothing here fetches.
 */
import type { ObjectiveProgress, PlayListItem } from "@/lib/api"
import type { EvidenceRecommendation } from "@/lib/intelligence-evidence-api"
import { tierOf } from "@/components/plays/plays-board-model"
import { humanizeMetricKey } from "@/lib/dashboard/business-kpis"
import { CANONICAL_GOAL_CATEGORY } from "@/lib/goals/goals-overview"
import { PROMOTION_PERIODS } from "@/lib/goals/goal-promotion"

/** How a goal's result is counted, as Core reports it. Unknown stays null. */
export type GoalMeasure = { metricKey: string; target: number | null; period: string | null; current: number | null }

export type GoalPlan = { goalId: string; statement: string; plan: ObjectiveProgress["plan"]; measure?: GoalMeasure | null }

/** How firmly Intelligence matched the records behind a recommendation. */
export type EvidenceStrength = "confirmed" | "candidate" | "unknown"

export type RecommendationReason =
  | { kind: "goal"; goalId: string; statement: string; movesPrimary: boolean; why: string | null; stepStatus?: string | null }
  | {
      kind: "evidence"
      id: string
      title: string
      description: string
      verified: boolean
      strength?: EvidenceStrength
      recordCount?: number | null
      /**
       * Distinct connected systems behind the match. Core sends connection ids, not vendor
       * names, so only the count is shown (vendor labels are a Core ask).
       */
      systemCount?: number
      /** Intelligence's own estimate; null means none was made, never zero. */
      impact?: number | null
      causalClaim?: boolean
      approvalRequired?: boolean
    }

/**
 * What a recommendation rests on, strongest first. "library" is a catalog suggestion that
 * nothing in this workspace's data points to; it must never read as evidence-based advice.
 */
export type RecommendationBasis = "goal_and_evidence" | "goal" | "evidence" | "library"

export type Connected = { state: "yes" } | { state: "no"; needs: string[] } | { state: "unknown" }
export type Installed = "yes" | "paused" | "no"
export type CanAct = "yes" | "observe" | "recommend" | "no"

export type NextStep = { label: string; href: string }

export type TopRecommendation = {
  playKey: string
  name: string
  summary: string | null
  reasons: RecommendationReason[]
  basis: RecommendationBasis
  /** Not in this workspace's Play catalog: shown, but readiness is unknown. */
  inCatalog: boolean
  connected: Connected
  installed: Installed
  canAct: CanAct
  next: NextStep
}

const VENDOR_LABEL: Record<string, string> = {
  freshservice: "Freshservice",
  freshdesk: "Freshdesk",
  zendesk: "Zendesk",
  servicenow: "ServiceNow",
  hubspot: "HubSpot",
  salesforce: "Salesforce",
  okta: "Okta",
  gmail: "Gmail",
  stripe: "Stripe",
  quickbooks: "QuickBooks",
}

function vendorLabel(vendor: string): string {
  return VENDOR_LABEL[vendor] ?? vendor.replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())
}

export function connectedOf(item: PlayListItem | undefined): Connected {
  if (!item) return { state: "unknown" }
  const raw = (item.readiness as { connector_groups?: unknown }).connector_groups
  const groups = Array.isArray(raw) ? (raw as Array<{ status?: string; vendors?: unknown }>) : []
  const missing = groups
    .filter((g) => g && g.status !== "AVAILABLE")
    .map((g) => (Array.isArray(g.vendors) ? (g.vendors as string[]).map(vendorLabel).join(" or ") : ""))
    .filter(Boolean)
  if (missing.length) return { state: "no", needs: missing }
  if (item.readiness.dependency_status === "MISSING" || item.readiness.dependency_status === "EXTERNAL_CONNECTION_REQUIRED") {
    return groups.length ? { state: "no", needs: [] } : { state: "unknown" }
  }
  return { state: "yes" }
}

export function installedOf(item: PlayListItem | undefined): Installed {
  if (!item?.installation) return "no"
  return tierOf(item) === "off" ? "paused" : "yes"
}

export function canActOf(item: PlayListItem | undefined): CanAct {
  if (!item) return "no"
  const tier = tierOf(item)
  if (tier === "act") return "yes"
  if (tier === "observe" || tier === "recommend") return tier
  return "no"
}

function playHref(playKey: string): string {
  return `/plays/${encodeURIComponent(playKey)}`
}

/** One next step, in the order a person has to do them. */
export function nextStepOf(playKey: string, connected: Connected, installed: Installed, canAct: CanAct): NextStep {
  if (connected.state === "no") {
    return { label: connected.needs.length === 1 ? `Connect ${connected.needs[0]}` : "Connect what it needs", href: "/connectors" }
  }
  if (installed === "no") return { label: "Set up in Observe", href: playHref(playKey) }
  if (installed === "paused") return { label: "Resume set-up", href: playHref(playKey) }
  if (canAct !== "yes") return { label: "Review its authority", href: playHref(playKey) }
  return { label: "Open", href: playHref(playKey) }
}

/** A Play key used as a name (outside the catalog) reads as words, never as a slug. */
export function readableName(name: string): string {
  if (!/^[a-z0-9]+(?:[-_][a-z0-9]+)+$/.test(name)) return name
  const words = name.replace(/[-_]+/g, " ")
  return words.charAt(0).toUpperCase() + words.slice(1)
}

function basisOf(reasons: RecommendationReason[]): RecommendationBasis {
  const goal = reasons.some((x) => x.kind === "goal")
  const evidence = reasons.some((x) => x.kind === "evidence")
  return goal && evidence ? "goal_and_evidence" : goal ? "goal" : evidence ? "evidence" : "library"
}

function rank(r: TopRecommendation): number {
  const goal = r.reasons.filter((x): x is Extract<RecommendationReason, { kind: "goal" }> => x.kind === "goal")
  const evidence = r.reasons.some((x) => x.kind === "evidence")
  if (goal.some((g) => g.movesPrimary)) return evidence ? 0 : 1
  if (goal.length) return evidence ? 2 : 3
  return 4
}

function closeness(r: TopRecommendation): number {
  if (!r.inCatalog) return 4
  if (r.connected.state === "no") return 3
  if (r.installed !== "yes") return 2
  if (r.canAct !== "yes") return 1
  return 0
}

export function buildTopRecommendations(input: {
  goals: GoalPlan[]
  evidence: EvidenceRecommendation[]
  plays: PlayListItem[]
}): TopRecommendation[] {
  const catalog = new Map(input.plays.map((item) => [item.play.key.trim().toLowerCase(), item]))
  const byKey = new Map<string, { name: string; reasons: RecommendationReason[] }>()
  const add = (playKey: string, name: string, reason: RecommendationReason) => {
    const key = playKey.trim().toLowerCase()
    if (!key) return
    const entry = byKey.get(key) ?? { name, reasons: [] }
    entry.reasons.push(reason)
    byKey.set(key, entry)
  }

  for (const goal of input.goals) {
    for (const step of goal.plan ?? []) {
      if (!step?.playKey) continue
      add(step.playKey, step.name || step.playKey, {
        kind: "goal",
        goalId: goal.goalId,
        statement: goal.statement,
        movesPrimary: Boolean(step.movesPrimary),
        why: typeof step.why === "string" && step.why.trim() ? step.why.trim() : null,
        stepStatus: typeof step.status === "string" ? step.status : null,
      })
    }
  }
  for (const rec of input.evidence) {
    if (!rec?.recommended_play_key) continue
    const strength = rec.finding?.evidence_strength
    add(rec.recommended_play_key, rec.recommended_play_key, {
      kind: "evidence",
      id: rec.id,
      title: rec.title,
      description: rec.description,
      verified: rec.outcome_verified === true,
      strength: strength === "exact_key" ? "confirmed" : strength === "candidate" ? "candidate" : "unknown",
      recordCount: typeof rec.finding?.record_count === "number" ? rec.finding.record_count : null,
      systemCount: new Set((rec.sources ?? []).map((src) => src?.connector_id).filter(Boolean)).size,
      impact: typeof rec.business_impact === "number" && Number.isFinite(rec.business_impact) ? rec.business_impact : null,
      causalClaim: rec.causal_claim === true,
      approvalRequired: rec.approval_required !== false,
    })
  }

  return [...byKey.entries()]
    .map(([key, entry]) => {
      const item = catalog.get(key)
      const connected = connectedOf(item)
      const installed = installedOf(item)
      const canAct = canActOf(item)
      const playKey = item?.play.key ?? key
      return {
        playKey,
        name: item?.play.name ?? readableName(entry.name),
        summary: item?.play.objective ?? null,
        reasons: entry.reasons,
        basis: basisOf(entry.reasons),
        inCatalog: Boolean(item),
        connected,
        installed,
        canAct,
        next: nextStepOf(playKey, connected, installed, canAct),
      } satisfies TopRecommendation
    })
    .map((r, index) => ({ r, index }))
    .sort((a, b) => rank(a.r) - rank(b.r) || closeness(a.r) - closeness(b.r) || a.index - b.index)
    .map(({ r }) => r)
}

/** The one sentence under a Play: why it is here. */
export function reasonLine(r: TopRecommendation): string {
  const goals = r.reasons.filter((x): x is Extract<RecommendationReason, { kind: "goal" }> => x.kind === "goal")
  const evidence = r.reasons.filter((x): x is Extract<RecommendationReason, { kind: "evidence" }> => x.kind === "evidence")
  if (goals.length) {
    const main = goals.find((g) => g.movesPrimary)
    const first = main ?? goals[0]
    const statement = first.statement.trim().replace(/[.!?。]+$/u, "")
    const more = goals.length > 1 ? ` and ${goals.length - 1} more ${goals.length === 2 ? "goal" : "goals"}` : ""
    return main ? `Moves the main number of “${statement}”${more}.` : `Supports “${statement}”${more}.`
  }
  if (evidence.length) return `Evidence: ${evidence[0].title}. Review before acting.`
  return "Recommended."
}

export const CONNECTED_LABEL = (c: Connected): string =>
  c.state === "yes" ? "Connected" : c.state === "no" ? (c.needs.length === 1 ? `Needs ${c.needs[0]}` : "Not connected") : "Connection unknown"
export const INSTALLED_LABEL: Record<Installed, string> = { yes: "Installed", paused: "Set-up paused", no: "Not installed" }
export const CAN_ACT_LABEL: Record<CanAct, string> = { yes: "Act granted", observe: "Observe only", recommend: "Recommend only", no: "Not on" }

export type RecommendationSources = {
  goals: GoalPlan[]
  evidence: EvidenceRecommendation[]
  /** Goals whose plan could not be read: said, never silently dropped. */
  goalsUnread: number
  /** Evidence could not be read (not served, forbidden or failed). */
  evidenceUnavailable: boolean
}

const MAX_GOALS = 6

/** Reads the sources for one workspace (the caller binds the scope). Each failure is reported, and none is filled in. */
export async function loadRecommendationSources(deps: {
  listGoals: () => Promise<Array<{ id: string; objective: string; category?: string | null; status: string }>>
  progress: (goalId: string) => Promise<ObjectiveProgress>
  evidence: () => Promise<{ recommendations: EvidenceRecommendation[] }>
}): Promise<RecommendationSources> {
  const [goalsResult, evidenceResult] = await Promise.allSettled([deps.listGoals(), deps.evidence()])
  const measurable = goalsResult.status === "fulfilled"
    ? goalsResult.value.filter((g) => g.category === CANONICAL_GOAL_CATEGORY && g.status === "active").slice(0, MAX_GOALS)
    : []
  const plans = await Promise.allSettled(measurable.map((g) => deps.progress(g.id)))
  const goals: GoalPlan[] = []
  let goalsUnread = goalsResult.status === "rejected" ? 1 : 0
  plans.forEach((result, i) => {
    if (result.status === "fulfilled" && Array.isArray(result.value?.plan)) {
      const p = result.value
      goals.push({
        goalId: measurable[i].id,
        statement: p.statement || measurable[i].objective,
        plan: p.plan,
        measure: p.metricKey
          ? {
              metricKey: p.metricKey,
              target: typeof p.target === "number" ? p.target : null,
              period: p.period || null,
              current: typeof p.current === "number" ? p.current : null,
            }
          : null,
      })
    } else goalsUnread += 1
  })
  const evidence = evidenceResult.status === "fulfilled" && Array.isArray(evidenceResult.value?.recommendations) ? evidenceResult.value.recommendations : []
  return { goals, evidence, goalsUnread, evidenceUnavailable: evidenceResult.status === "rejected" }
}

/** What the recommendation rests on, in plain words. Library picks say they are not personal. */
export const BASIS_LABEL: Record<RecommendationBasis, string> = {
  goal_and_evidence: "Goal plan and evidence",
  goal: "Goal plan",
  evidence: "Evidence in your systems",
  library: "Library suggestion",
}

/** How firmly the records matched, without upgrading a candidate to a finding. */
export function evidenceLine(reason: Extract<RecommendationReason, { kind: "evidence" }>): string {
  const count = reason.recordCount ?? null
  const n = reason.systemCount ?? 0
  const systems = n > 0 ? ` in ${n} connected ${n === 1 ? "system" : "systems"}` : ""
  const records = count != null ? `${count} ${count === 1 ? "record" : "records"}` : "records"
  if (reason.strength === "confirmed") return `Confirmed match across ${records}${systems}.`
  if (reason.strength === "candidate") return `Possible match across ${records}${systems}. Not confirmed yet.`
  return `Based on ${records}${systems}. Match strength not reported.`
}

/** The impact estimate Core sent, or plainly none. */
export function impactLine(reason: Extract<RecommendationReason, { kind: "evidence" }>): string {
  const estimate = reason.impact != null ? `Estimated impact: ${reason.impact.toLocaleString()}.` : "No impact estimate."
  return reason.causalClaim ? estimate : `${estimate} It doesn’t claim this play will cause a change.`
}

/** How a goal's result is counted. A finished run is not the goal met. */
export function measureLine(goal: GoalPlan): string {
  const m = goal.measure
  if (!m) return "Measurement not set yet. Runs are recorded, but nothing counts toward this goal until it is."
  const window = PROMOTION_PERIODS.find((p) => p.id === m.period)?.label.toLowerCase()
  const target = m.target != null ? `, target ${m.target.toLocaleString()}${window ? `, ${window}` : ""}` : ""
  const now = m.current != null ? `. Verified so far: ${m.current.toLocaleString()}` : ". No verified value yet"
  return `Counted on ${humanizeMetricKey(m.metricKey)}${target}${now}.`
}

/** How many of the three set-up states are done, for a compact row. */
export function readinessCount(r: TopRecommendation): number {
  return (r.connected.state === "yes" ? 1 : 0) + (r.installed === "yes" ? 1 : 0) + (r.canAct === "yes" ? 1 : 0)
}

export type RecommendationGroup =
  | { kind: "goal"; goal: GoalPlan; items: TopRecommendation[] }
  | { kind: "evidence"; items: TopRecommendation[] }
  | { kind: "library"; items: TopRecommendation[] }

/**
 * One group per goal, so a goal is described once, not on every row. A Play serving several
 * goals sits under the goal whose main number it moves (else the first), never twice.
 */
export function groupRecommendations(items: TopRecommendation[], goals: GoalPlan[], library: TopRecommendation[] = []): RecommendationGroup[] {
  const byGoal = new Map<string, TopRecommendation[]>()
  const evidenceOnly: TopRecommendation[] = []
  for (const r of items) {
    const goalReasons = r.reasons.filter((x): x is Extract<RecommendationReason, { kind: "goal" }> => x.kind === "goal")
    if (!goalReasons.length) {
      evidenceOnly.push(r)
      continue
    }
    const home = goalReasons.find((g) => g.movesPrimary) ?? goalReasons[0]
    byGoal.set(home.goalId, [...(byGoal.get(home.goalId) ?? []), r])
  }
  const groups: RecommendationGroup[] = goals
    .filter((g) => byGoal.has(g.goalId))
    .map((goal) => ({ kind: "goal" as const, goal, items: byGoal.get(goal.goalId)! }))
  if (evidenceOnly.length) groups.push({ kind: "evidence", items: evidenceOnly })
  if (library.length) groups.push({ kind: "library", items: library })
  return groups
}

/** The reason a row gives inside its goal group, without repeating the goal. */
export function roleLine(r: TopRecommendation, goalId: string): string {
  const goals = r.reasons.filter((x): x is Extract<RecommendationReason, { kind: "goal" }> => x.kind === "goal")
  const here = goals.find((g) => g.goalId === goalId)
  const others = goals.length - (here ? 1 : 0)
  const role = here?.movesPrimary ? "Moves the main number" : "Supports this goal"
  return others > 0 ? `${role}. Also in the plan for ${others} more ${others === 1 ? "goal" : "goals"}.` : `${role}.`
}

const LIBRARY_LIMIT = 3

/**
 * Catalog Plays this workspace could set up today that no goal or evidence points to.
 * Shown apart and labelled as general, so they are never mistaken for personal advice.
 */
export function librarySuggestions(plays: PlayListItem[], recommended: TopRecommendation[], limit = LIBRARY_LIMIT): TopRecommendation[] {
  const norm = (v: string) => v.trim().toLowerCase().replace(/[^a-z0-9]+/g, " ")
  const taken = new Set(recommended.flatMap((r) => [norm(r.playKey), norm(r.name)]))
  const out: TopRecommendation[] = []
  for (const item of plays) {
    if (out.length >= limit) break
    if (taken.has(norm(item.play.key)) || taken.has(norm(item.play.name)) || item.installation) continue
    const connected = connectedOf(item)
    if (connected.state !== "yes") continue
    const installed = installedOf(item)
    const canAct = canActOf(item)
    out.push({
      playKey: item.play.key,
      name: item.play.name,
      summary: item.play.objective ?? null,
      reasons: [],
      basis: "library",
      inCatalog: true,
      connected,
      installed,
      canAct,
      next: nextStepOf(item.play.key, connected, installed, canAct),
    })
  }
  return out
}

/**
 * The set-up state every row in a group shares, said once in the group's header so rows only
 * show what differs. Null when the rows differ or a Play is outside the catalog.
 */
export function sharedSetup(items: TopRecommendation[]): string | null {
  if (items.length < 2 || items.some((r) => !r.inCatalog)) return null
  const key = (r: TopRecommendation) => `${CONNECTED_LABEL(r.connected)}|${r.installed}|${r.canAct}`
  const first = key(items[0])
  if (items.some((r) => key(r) !== first)) return null
  const r = items[0]
  const parts = [CONNECTED_LABEL(r.connected), r.installed === "yes" ? (r.canAct === "yes" ? "all can act" : `all installed, ${CAN_ACT_LABEL[r.canAct].toLowerCase()}`) : r.installed === "paused" ? "set-up paused" : "none installed"]
  return parts.join(" · ").replace(/^Connected/, "All connected")
}

/** How this Play relates to a goal, as a short tag: the goal's words stay in its group header. */
export function relevanceOf(r: TopRecommendation): { goalId: string; statement: string; label: string } | null {
  const goals = r.reasons.filter((x): x is Extract<RecommendationReason, { kind: "goal" }> => x.kind === "goal")
  const home = goals.find((g) => g.movesPrimary) ?? goals[0]
  if (!home) return null
  return { goalId: home.goalId, statement: home.statement.trim().replace(/[.!?。]+$/u, ""), label: home.movesPrimary ? "Moves the main number" : "Supports" }
}

/** The strongest evidence behind an evidence recommendation, as the row shows it. */
export function strengthLabel(r: TopRecommendation): { strength: EvidenceStrength; label: string } | null {
  const ev = r.reasons.filter((x): x is Extract<RecommendationReason, { kind: "evidence" }> => x.kind === "evidence")
  if (!ev.length) return null
  const best = ev.find((e) => e.strength === "confirmed") ?? ev.find((e) => e.strength === "candidate") ?? ev[0]
  const strength = best.strength ?? "unknown"
  return { strength, label: strength === "confirmed" ? "Confirmed match" : strength === "candidate" ? "Possible match" : "Strength not reported" }
}
