import { describe, expect, it, vi } from "vitest"
import type { ObjectiveProgress, PlayListItem } from "@/lib/api"
import {
  buildTopRecommendations,
  canActOf,
  connectedOf,
  installedOf,
  loadRecommendationSources,
  nextStepOf,
  reasonLine,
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

  it("ranks goal movers first, closest to running first, then supporting, then Nexus evidence", () => {
    const items = buildTopRecommendations({ goals, evidence, plays })
    expect(items.map((i) => i.playKey)).toEqual(["ticket-intake", "sla-rescue", "containment", "customer-rescue", "not-in-catalog"])
  })

  it("explains why, and never invents readiness for a Play outside the catalog", () => {
    const items = buildTopRecommendations({ goals, evidence, plays })
    expect(reasonLine(items[1])).toBe("Moves the main number of “Reduce SLA breaches”.")
    expect(reasonLine(items[2])).toBe("Supports “Reduce SLA breaches”.")
    expect(reasonLine(items[3])).toBe("Nexus: Review cross-system customer records. Review before acting.")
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
    expect(sources.goalsUnread).toBe(1)
    expect(sources.evidenceUnavailable).toBe(true)
    expect(sources.evidence).toEqual([])
  })
})
