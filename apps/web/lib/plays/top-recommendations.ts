/**
 * Plays → Top recommendations. Joins what Core already says, and nothing else:
 *   - the plan of each active measurable Goal (Core objective progress: `plan[]` with `why`),
 *   - Nexus evidence recommendations (`recommended_play_key`, advisory only),
 *   - `/api/plays` readiness and installation for the three states people need apart:
 *     connected, installed, and allowed to act.
 * No score is invented: order is "moves a goal's main number", then "supports a goal", then
 * "Nexus evidence only", and within each, closer to running first.
 */
import type { ObjectiveProgress, PlayListItem } from "@/lib/api"
import type { EvidenceRecommendation } from "@/lib/intelligence-evidence-api"
import { tierOf } from "@/components/plays/plays-board-model"

export type GoalPlan = { goalId: string; statement: string; plan: ObjectiveProgress["plan"] }

export type RecommendationReason =
  | { kind: "goal"; goalId: string; statement: string; movesPrimary: boolean; why: string | null }
  | { kind: "evidence"; id: string; title: string; description: string; verified: boolean }

export type Connected = { state: "yes" } | { state: "no"; needs: string[] } | { state: "unknown" }
export type Installed = "yes" | "paused" | "no"
export type CanAct = "yes" | "observe" | "recommend" | "no"

export type NextStep = { label: string; href: string }

export type TopRecommendation = {
  playKey: string
  name: string
  summary: string | null
  reasons: RecommendationReason[]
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

function rank(r: TopRecommendation): number {
  const goal = r.reasons.filter((x): x is Extract<RecommendationReason, { kind: "goal" }> => x.kind === "goal")
  if (goal.some((g) => g.movesPrimary)) return 0
  if (goal.length) return 1
  return 2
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
      })
    }
  }
  for (const rec of input.evidence) {
    if (!rec?.recommended_play_key) continue
    add(rec.recommended_play_key, rec.recommended_play_key, {
      kind: "evidence",
      id: rec.id,
      title: rec.title,
      description: rec.description,
      verified: rec.outcome_verified === true,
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
        name: item?.play.name ?? entry.name,
        summary: item?.play.objective ?? null,
        reasons: entry.reasons,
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
  if (evidence.length) return `Nexus: ${evidence[0].title}. Review before acting.`
  return "Recommended."
}

export const CONNECTED_LABEL = (c: Connected): string =>
  c.state === "yes" ? "Connected" : c.state === "no" ? (c.needs.length === 1 ? `Needs ${c.needs[0]}` : "Not connected") : "Connection unknown"
export const INSTALLED_LABEL: Record<Installed, string> = { yes: "Installed", paused: "Set-up paused", no: "Not installed" }
export const CAN_ACT_LABEL: Record<CanAct, string> = { yes: "Can act", observe: "Observe only", recommend: "Recommend only", no: "Can't act yet" }

export type RecommendationSources = {
  goals: GoalPlan[]
  evidence: EvidenceRecommendation[]
  /** Goals whose plan could not be read: said, never silently dropped. */
  goalsUnread: number
  /** Nexus evidence could not be read (not served, forbidden or failed). */
  evidenceUnavailable: boolean
}

const MAX_GOALS = 6

/** Reads the sources for one workspace. Each failure is reported, and none is filled in. */
export async function loadRecommendationSources(deps: {
  listGoals: () => Promise<Array<{ id: string; objective: string; category?: string | null; status: string }>>
  progress: (goalId: string) => Promise<ObjectiveProgress>
  evidence: () => Promise<{ recommendations: EvidenceRecommendation[] }>
}): Promise<RecommendationSources> {
  const [goalsResult, evidenceResult] = await Promise.allSettled([deps.listGoals(), deps.evidence()])
  const measurable = goalsResult.status === "fulfilled"
    ? goalsResult.value.filter((g) => g.category === "objective" && g.status === "active").slice(0, MAX_GOALS)
    : []
  const plans = await Promise.allSettled(measurable.map((g) => deps.progress(g.id)))
  const goals: GoalPlan[] = []
  let goalsUnread = goalsResult.status === "rejected" ? 1 : 0
  plans.forEach((result, i) => {
    if (result.status === "fulfilled" && Array.isArray(result.value?.plan)) {
      goals.push({ goalId: measurable[i].id, statement: result.value.statement || measurable[i].objective, plan: result.value.plan })
    } else goalsUnread += 1
  })
  const evidence = evidenceResult.status === "fulfilled" && Array.isArray(evidenceResult.value?.recommendations) ? evidenceResult.value.recommendations : []
  return { goals, evidence, goalsUnread, evidenceUnavailable: evidenceResult.status === "rejected" }
}
