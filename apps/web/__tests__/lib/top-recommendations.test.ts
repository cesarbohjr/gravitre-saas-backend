import { describe, expect, it, vi } from "vitest"
import type { ObjectiveProgress, PlayListItem } from "@/lib/api"
import {
  buildTopRecommendations,
  canActOf,
  connectedOf,
  installedOf,
  evidenceLine,
  groupRecommendations,
  impactLine,
  librarySuggestions,
  loadRecommendationSources,
  measureLine,
  roleLine,
  nextStepOf,
  reasonLine,
  relevanceOf,
  sharedSetup,
  strengthLabel,
  type TopRecommendation,
} from "@/lib/plays/top-recommendations"

function play(key: string, opts: { groups?: Array<{ status: string; vendors: string[] }>; mode?: string; status?: string; deps?: string } = {}): PlayListItem {
  return {
    play: { key, name: key.replace(/-/g, " "), version: "1", objective: `${key} does work`, executable: true, executionAuthority: "canonical" },
    readiness: {
      play_key: key,
      dependency_status: (opts.deps ?? "AVAILABLE") as PlayListItem["readiness"]["dependency_status"],
      observe_ready: true,
      recommend_ready: true,
      act_with_approval_ready: true,
      act_within_policy_ready: false,
      blockers: [],
      ...(opts.groups ? { connector_groups: opts.groups } : {}),
    } as PlayListItem["readiness"],
    workflowBindings: [],
    workflowBindingCount: 0,
    installation: opts.mode ? { id: `i-${key}`, playKey: key, playVersion: "1", operatingMode: opts.mode as never, status: opts.status ?? "active" } : null,
  }
}

const plays = [
  play("sla-rescue", { groups: [{ status: "AVAILABLE", vendors: ["freshservice"] }] }),
  play("ticket-intake", { groups: [{ status: "AVAILABLE", vendors: ["freshservice"] }], mode: "ACT WITH APPROVAL" }),
  play("containment", { groups: [{ status: "MISSING", vendors: ["okta"] }] }),
  play("customer-rescue", { mode: "OBSERVE" }),
  play("paused-play", { mode: "OBSERVE", status: "paused" }),
]

describe("readiness keeps connected, installed and allowed to act apart", () => {
  it("connected is about connections only", () => {
    expect(connectedOf(plays[0])).toEqual({ state: "yes" })
    expect(connectedOf(plays[2])).toEqual({ state: "no", needs: ["Okta"] })
    expect(connectedOf(undefined)).toEqual({ state: "unknown" })
    expect(connectedOf(play("idp", { groups: [{ status: "MISSING", vendors: ["okta", "azure_ad"] }] }))).toEqual({ state: "no", needs: ["Okta or Azure Ad"] })
  })
  it("installed is not allowed to act", () => {
    expect([installedOf(plays[0]), canActOf(plays[0])]).toEqual(["no", "no"])
    expect([installedOf(plays[3]), canActOf(plays[3])]).toEqual(["yes", "observe"])
    expect([installedOf(plays[1]), canActOf(plays[1])]).toEqual(["yes", "yes"])
    expect([installedOf(plays[4]), canActOf(plays[4])]).toEqual(["paused", "no"])
  })
  it("offers the one next step in the order it must happen", () => {
    expect(nextStepOf("x", { state: "no", needs: ["Okta"] }, "no", "no")).toEqual({ label: "Connect Okta", href: "/connectors" })
    expect(nextStepOf("x", { state: "yes" }, "no", "no").label).toBe("Set up in Observe")
    expect(nextStepOf("x", { state: "yes" }, "paused", "no").label).toBe("Resume set-up")
    expect(nextStepOf("x", { state: "yes" }, "yes", "observe").label).toBe("Review its authority")
    expect(nextStepOf("x", { state: "yes" }, "yes", "yes")).toEqual({ label: "Open", href: "/plays/x" })
  })
})

describe("top recommendations", () => {
  const goals = [
    {
      goalId: "g1",
      statement: "Reduce SLA breaches",
      plan: [
        { playKey: "containment", name: "Containment", why: "Helps during incidents", status: "blocked", movesPrimary: false },
        { playKey: "sla-rescue", name: "SLA Rescue", why: "Warns before breach", status: "ready", movesPrimary: true },
        { playKey: "ticket-intake", name: "Ticket Intake", why: "", status: "ready", movesPrimary: true },
      ],
    },
  ]
  const evidence = [
    { id: "rec-1", title: "Review cross-system customer records", description: "14 records share an identity key.", kind: "x", sources: [], recommended_play_key: "customer-rescue", advisory_only: true, approval_required: true, business_impact: null, outcome_verified: false },
    { id: "rec-2", title: "Unknown play", description: "d", kind: "x", sources: [], recommended_play_key: "not-in-catalog", advisory_only: true, approval_required: true, business_impact: null, outcome_verified: false },
  ]

  it("ranks goal movers first, closest to running first, then supporting, then evidence", () => {
    const items = buildTopRecommendations({ goals, evidence, plays })
    expect(items.map((i) => i.playKey)).toEqual(["ticket-intake", "sla-rescue", "containment", "customer-rescue", "not-in-catalog"])
  })

  it("explains why, and never invents readiness for a Play outside the catalog", () => {
    const items = buildTopRecommendations({ goals, evidence, plays })
    expect(reasonLine(items[1])).toBe("Moves the main number of “Reduce SLA breaches”.")
    expect(reasonLine(items[2])).toBe("Supports “Reduce SLA breaches”.")
    expect(reasonLine(items[3])).toBe("Evidence: Review cross-system customer records. Review before acting.")
    const unknown = items.at(-1)!
    expect(unknown.inCatalog).toBe(false)
    expect(unknown.connected).toEqual({ state: "unknown" })
  })

  it("merges a Play recommended by several goals into one entry", () => {
    const two = [...goals, { goalId: "g2", statement: "Faster first response", plan: [{ playKey: "SLA-Rescue", name: "SLA Rescue", why: "x", status: "ready", movesPrimary: false }] }]
    const items = buildTopRecommendations({ goals: two, evidence: [], plays })
    const sla = items.find((i) => i.playKey === "sla-rescue")!
    expect(sla.reasons).toHaveLength(2)
    expect(reasonLine(sla)).toBe("Moves the main number of “Reduce SLA breaches” and 1 more goal.")
    expect(reasonLine({ ...sla, reasons: [{ kind: "goal", goalId: "g", statement: "Cut churn.", movesPrimary: false, why: null }] })).toBe("Supports “Cut churn”.")
  })
})

describe("what a recommendation rests on", () => {
  const goals = [
    { goalId: "g1", statement: "Reduce SLA breaches", measure: { metricKey: "sla_breach_rate", target: 5, period: "month", current: null }, plan: [
      { playKey: "sla-rescue", name: "SLA Rescue", why: "Warns", status: "ready", movesPrimary: true },
      { playKey: "customer-rescue", name: "Customer Rescue", why: "", status: "ready", movesPrimary: false },
    ] },
    { goalId: "g2", statement: "Faster response", plan: [{ playKey: "sla-rescue", name: "SLA Rescue", why: "", status: "ready", movesPrimary: false }] },
  ]
  const confirmed = { id: "e1", title: "Shared customers", description: "d", kind: "x", sources: [{ connector_id: "hubspot", object_type: "contact", external_id: "1" }, { connector_id: "freshservice", object_type: "requester", external_id: "2" }], recommended_play_key: "customer-rescue", advisory_only: true, approval_required: true, business_impact: null, outcome_verified: false, finding: { evidence_strength: "exact_key", record_count: 14 } }
  const candidate = { ...confirmed, id: "e2", recommended_play_key: "containment", finding: { evidence_strength: "candidate", record_count: 3 }, business_impact: 1200 }

  it("labels the basis and ranks goal plus evidence above a goal alone", () => {
    const items = buildTopRecommendations({ goals: [goals[0]], evidence: [confirmed, candidate], plays })
    expect(items.map((i) => [i.playKey, i.basis])).toEqual([
      ["sla-rescue", "goal"],
      ["customer-rescue", "goal_and_evidence"],
      ["containment", "evidence"],
    ])
  })

  it("never upgrades a candidate match, and says when no impact was estimated", () => {
    const items = buildTopRecommendations({ goals: [], evidence: [confirmed, candidate], plays })
    const [a, b] = items.map((i) => i.reasons[0]) as Array<Extract<(typeof items)[0]["reasons"][0], { kind: "evidence" }>>
    expect(evidenceLine(a)).toBe("Confirmed match across 14 records in 2 connected systems.")
    expect(evidenceLine(b)).toBe("Possible match across 3 records in 2 connected systems. Not confirmed yet.")
    expect(impactLine(a)).toBe("No impact estimate. It doesn’t claim this play will cause a change.")
    expect(impactLine(b)).toContain("Estimated impact: 1,200.")
  })

  it("says how the goal is counted, and that unknown is unknown", () => {
    expect(measureLine(goals[0])).toBe("Counted on SLA breach rate, target 5, last 30 days. No verified value yet.")
    expect(measureLine(goals[1])).toContain("Measurement not set yet")
  })

  it("describes each goal once and puts a shared Play under the goal it moves", () => {
    const items = buildTopRecommendations({ goals, evidence: [candidate], plays })
    const groups = groupRecommendations(items, goals)
    expect(groups.map((g) => (g.kind === "goal" ? g.goal.goalId : g.kind))).toEqual(["g1", "evidence"])
    const g1 = groups[0]
    expect(g1.items.map((i) => i.playKey)).toEqual(["sla-rescue", "customer-rescue"])
    expect(roleLine(g1.items[0], "g1")).toBe("Moves the main number. Also in the plan for 1 more goal.")
    expect(roleLine(g1.items[1], "g1")).toBe("Supports this goal.")
  })

  it("keeps library picks apart: connected, not installed, not already recommended", () => {
    const items = buildTopRecommendations({ goals: [goals[0]], evidence: [], plays })
    const library = librarySuggestions(plays, items)
    expect(library.map((i) => [i.playKey, i.basis])).toEqual([])
    const extra = [...plays, play("lead-routing", { groups: [{ status: "AVAILABLE", vendors: ["hubspot"] }] }), play("needs-okta", { groups: [{ status: "MISSING", vendors: ["okta"] }] })]
    expect(librarySuggestions(extra, items).map((i) => [i.playKey, i.basis, i.reasons.length])).toEqual([["lead-routing", "library", 0]])
  })
})

describe("loading the sources", () => {
  const progress = (plan: ObjectiveProgress["plan"]) => ({ statement: "S", plan }) as ObjectiveProgress

  it("reads plans only for active measurable goals and reports what it could not read", async () => {
    const read = vi.fn(async (id: string) => {
      if (id === "bad") throw new Error("500")
      return progress([{ playKey: "sla-rescue", name: "SLA", why: "", status: "ready", movesPrimary: true }])
    })
    const sources = await loadRecommendationSources({
      listGoals: async () => [
        { id: "g1", objective: "A", category: "objective", status: "active" },
        { id: "bad", objective: "B", category: "objective", status: "active" },
        { id: "draft", objective: "C", category: "objective", status: "draft" },
        { id: "legacy", objective: "D", category: "growth", status: "active" },
      ],
      progress: read,
      evidence: async () => {
        throw Object.assign(new Error("forbidden"), { status: 403 })
      },
    })
    expect(read.mock.calls.map((c) => c[0])).toEqual(["g1", "bad"])
    expect(sources.goals.map((g) => g.goalId)).toEqual(["g1"])
    expect(sources.goals[0].measure).toBeNull()
    expect(sources.goalsUnread).toBe(1)
    expect(sources.evidenceUnavailable).toBe(true)
    expect(sources.evidence).toEqual([])
  })
})

describe("names", () => {
  it("never shows a Play key as a name", async () => {
    const { readableName } = await import("@/lib/plays/top-recommendations")
    expect(readableName("renewal-save")).toBe("Renewal save")
    expect(readableName("SLA Rescue")).toBe("SLA Rescue")
  })
})

describe("group headers, relevance and evidence strength", () => {
  const rec = (over: Partial<TopRecommendation> = {}): TopRecommendation => ({
    playKey: "p",
    name: "P",
    summary: null,
    reasons: [],
    basis: "goal",
    inCatalog: true,
    connected: { state: "yes" },
    installed: "no",
    canAct: "no",
    next: { label: "Install", href: "/plays" },
    ...over,
  })
  it("says a shared set-up state once, and only when every row shares it", () => {
    expect(sharedSetup([rec(), rec({ playKey: "q" })])).toMatch(/^All connected · none installed$/)
    expect(sharedSetup([rec(), rec({ installed: "yes", canAct: "yes" })])).toBeNull()
    expect(sharedSetup([rec()])).toBeNull()
    expect(sharedSetup([rec(), rec({ inCatalog: false })])).toBeNull()
  })
  it("keeps goal relevance apart from evidence strength", () => {
    const r = rec({
      reasons: [
        { kind: "goal", goalId: "g1", statement: "Cut SLA breaches.", movesPrimary: false, why: null },
        { kind: "goal", goalId: "g2", statement: "Grow meetings", movesPrimary: true, why: null },
        { kind: "evidence", id: "e1", title: "t", description: "d", verified: false, strength: "candidate" },
        { kind: "evidence", id: "e2", title: "t", description: "d", verified: true, strength: "confirmed" },
      ],
    })
    expect(relevanceOf(r)).toEqual({ goalId: "g2", statement: "Grow meetings", label: "Moves the main number" })
    expect(strengthLabel(r)).toEqual({ strength: "confirmed", label: "Confirmed match" })
    expect(relevanceOf(rec())).toBeNull()
    expect(strengthLabel(rec())).toBeNull()
    expect(strengthLabel(rec({ reasons: [{ kind: "evidence", id: "e", title: "t", description: "d", verified: false }] }))?.label).toBe("Strength not reported")
  })
})

describe("label audit", () => {
  it("uses the product's words: no internal names, no overstated authority", async () => {
    const mod = await import("@/lib/plays/top-recommendations")
    const labels = [...Object.values(mod.BASIS_LABEL), ...Object.values(mod.CAN_ACT_LABEL), ...Object.values(mod.INSTALLED_LABEL)]
    for (const label of labels) {
      expect(label).not.toMatch(/nexus/i)
      expect(label.charAt(0)).toBe(label.charAt(0).toUpperCase())
    }
    expect(mod.CAN_ACT_LABEL.yes).toBe("Act granted")
  })
})
