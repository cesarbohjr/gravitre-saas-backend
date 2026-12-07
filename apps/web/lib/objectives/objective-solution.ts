/**
 * Presentation of Core's solution composition for an objective: which Plays Core found, what each
 * would use, whether it can run in this workspace, and what will be measured.
 *
 * Every value comes from Core's brief (`plan_objective`). Nothing here decides that something can
 * run or worked: a Play that is not installed, or whose connection is missing, is said to be so.
 */
import type { ObjectiveBrief, ObjectivePlanStep, ObjectiveResource } from "@/lib/api"
import { humanizeMetricKey } from "@/lib/dashboard/business-kpis"
import { STEP_READINESS } from "@/lib/objectives/objective-brief"

/** Provider ids as people know them. Unknown ids are shown title-cased, never dropped. */
const VENDOR_NAMES: Record<string, string> = {
  freshservice: "Freshservice",
  freshdesk: "Freshdesk",
  zendesk: "Zendesk",
  servicenow: "ServiceNow",
  halo_psa: "HaloPSA",
  autotask: "Autotask",
  connectwise: "ConnectWise",
  syncro: "Syncro",
  okta: "Okta",
  hubspot: "HubSpot",
  salesforce: "Salesforce",
  apollo: "Apollo",
  clay: "Clay",
  stripe: "Stripe",
  quickbooks: "QuickBooks",
  gmail: "Gmail",
  google_search_console: "Google Search Console",
  gravitre: "Gravitre web research",
}

export function vendorName(vendor: string | null | undefined): string {
  if (!vendor) return "Not chosen"
  return VENDOR_NAMES[vendor] ?? vendor.replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())
}

const PROVIDER_STATE: Record<string, string> = {
  executable: "connected and working",
  not_connected: "not connected",
  plan_limit: "its plan does not include this",
  auth_expired: "needs to be re-authorized",
  permission_denied: "missing a permission",
  rate_limited: "rate limited right now",
  unhealthy: "not responding right now",
}

export function providerState(state: string | null | undefined): string {
  return PROVIDER_STATE[String(state ?? "")] ?? "state not reported"
}

const CAPABILITY_NAMES: Record<string, string> = {
  "support.ticket.read": "Read tickets",
  "support.ticket.list": "List tickets",
  "support.ticket.update": "Update tickets",
  "prospect.discovery": "Find prospects",
  "crm.contact.create": "Create CRM contacts",
  "crm.read": "Read the CRM",
  "crm.write": "Write to the CRM",
}

export function capabilityName(capability: string): string {
  return CAPABILITY_NAMES[capability] ?? humanizeMetricKey(capability.replace(/\./g, "_"))
}

/** Core's order is kept within each group: what moves the main number first, then by readiness. */
export function rankResources(resources: ObjectiveResource[]): ObjectiveResource[] {
  const readiness: Record<string, number> = { ready: 0, degraded: 1, blocked: 2 }
  return resources
    .map((resource, index) => ({ resource, index }))
    .sort(
      (a, b) =>
        Number(b.resource.movesPrimary) - Number(a.resource.movesPrimary) ||
        (readiness[a.resource.status] ?? 3) - (readiness[b.resource.status] ?? 3) ||
        a.index - b.index,
    )
    .map(({ resource }) => resource)
}

export type ConnectionView = { text: string; ok: boolean }

/** What a Play reads from and writes to, said once per connector group. */
export function connectionsFor(resource: ObjectiveResource): ConnectionView[] {
  return (resource.connectorGroups ?? []).map((group) =>
    group.connected
      ? { text: `Uses ${vendorName(group.connected)}`, ok: true }
      : { text: `Needs one of: ${group.anyOf.map(vendorName).join(", ")}`, ok: false },
  )
}

export function measurementText(m: NonNullable<ObjectivePlanStep["measurement"]>[number] | undefined): string | null {
  if (!m) return null
  const where = m.sourceSystem ? `in ${vendorName(m.sourceSystem)}` : "in the source system"
  const after = typeof m.afterHours === "number" ? ` from ${m.afterHours === 1 ? "1 hour" : `${m.afterHours} hours`} after each action` : ""
  const window = typeof m.windowDays === "number" ? `, for up to ${m.windowDays} days` : ""
  return `Checked ${where}${after}${window}.`
}

export type ResourceView = {
  playKey: string
  name: string
  does: string | null
  role: string
  readiness: string
  moves: string[]
  connections: ConnectionView[]
  installed: boolean
  approvals: string
  measurement: string | null
  providers: Array<{ capability: string; chosen: string; others: string[] }>
}

export function resourceView(resource: ObjectiveResource, primaryMetric: string | null | undefined): ResourceView {
  const always = (resource.approvals ?? []).filter((a) => a.approval === "always").length
  const moves = resource.kpiKeys.map((key) => (key === primaryMetric ? `${humanizeMetricKey(key)} (main number)` : humanizeMetricKey(key)))
  return {
    playKey: resource.playKey,
    name: resource.name,
    does: resource.objective,
    role: resource.movesPrimary ? "Moves the main number" : "Supporting",
    readiness: STEP_READINESS[resource.status] ?? "Readiness not reported",
    moves,
    connections: connectionsFor(resource),
    installed: resource.installation !== null && resource.installation !== undefined,
    approvals:
      (resource.approvals ?? []).length === 0
        ? "Reads only. It writes nothing to your systems."
        : always
          ? `${always === 1 ? "Its write always waits" : `${always} writes always wait`} for your approval.`
          : "Writes follow your approval policy.",
    measurement: measurementText(resource.measurement?.[0]),
    providers: resource.capabilities.map((c) => ({
      capability: capabilityName(c.capability),
      chosen: c.vendor ? `${vendorName(c.vendor)}${c.status === "ready" ? "" : ` (${c.status})`}` : "No provider available",
      others: (c.providers ?? [])
        .filter((p) => p.vendor !== c.vendor)
        .map((p) => `${vendorName(p.vendor)}: ${providerState(p.state)}`),
    })),
  }
}

/** Core's `execution_requests`: only these operating modes may start a run. */
export const ACTING_MODES = new Set(["ACT WITH APPROVAL", "ACT WITHIN POLICY"])

export type RunReadiness = {
  /** Steps Core would start now: installed in this workspace and allowed to act. */
  startable: Array<{ playKey: string; name: string }>
  notInstalled: Array<{ playKey: string; name: string }>
  /** Installed, but set to observe or recommend only: Core reports `needs_action_mode`. */
  observeOnly: Array<{ playKey: string; name: string }>
  blocked: Array<{ playKey: string; name: string }>
  approvals: string
  cadence: string | null
  measurement: string | null
}

/**
 * The plan as Core would execute it (`execution_requests`): a step runs only when its Play is
 * installed and set to act. Blocked steps need a connection first. This mirrors Core's rule for
 * display; Core still decides at execute time.
 */
export function runReadiness(brief: ObjectiveBrief): RunReadiness {
  const steps = brief.plan?.steps ?? []
  const byKey = new Map((brief.resources ?? []).map((r) => [r.playKey, r]))
  const startable: RunReadiness["startable"] = []
  const notInstalled: RunReadiness["notInstalled"] = []
  const observeOnly: RunReadiness["observeOnly"] = []
  const blocked: RunReadiness["blocked"] = []
  for (const step of steps) {
    const entry = { playKey: step.playKey, name: step.name }
    const install = byKey.get(step.playKey)?.installation
    if (step.status === "blocked") blocked.push(entry)
    else if (!install) notInstalled.push(entry)
    else if (!ACTING_MODES.has(String(install.operatingMode ?? ""))) observeOnly.push(entry)
    else startable.push(entry)
  }
  for (const unlock of brief.plan?.unlocks ?? []) {
    if (!blocked.some((b) => b.playKey === unlock.playKey)) blocked.push({ playKey: unlock.playKey, name: unlock.name })
  }
  const cadence = brief.plan?.cadence
  const measure = cadence?.measure ? `Results are measured ${cadence.measure === "daily" ? "every day" : cadence.measure}` : null
  const replan = typeof cadence?.replanEveryDays === "number" ? `the plan is re-checked every ${cadence.replanEveryDays} days` : null
  const firstMeasurement = steps.flatMap((s) => s.measurement ?? [])[0]
  return {
    startable,
    notInstalled,
    observeOnly,
    blocked,
    approvals: brief.plan?.requiresApproval === false ? "This plan reads only. Nothing writes to your systems." : "Every write to your systems waits for approval before it happens.",
    cadence: measure && replan ? `${measure}, and ${replan}.` : measure ? `${measure}.` : replan ? `The ${replan}.` : null,
    measurement: measurementText(firstMeasurement),
  }
}

/** Metrics Core will watch for this objective, main number first. */
export function watchedMetrics(brief: ObjectiveBrief): Array<{ metricKey: string; label: string; main: boolean }> {
  const main = brief.contract.metricKey ?? null
  const keys = brief.contract.successMetrics?.length ? brief.contract.successMetrics : main ? [main] : []
  return keys.map((key) => ({
    metricKey: key,
    label: key === main && brief.contract.metricLabel ? brief.contract.metricLabel : humanizeMetricKey(key),
    main: key === main,
  }))
}
