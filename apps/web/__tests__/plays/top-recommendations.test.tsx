// @vitest-environment jsdom
import React, { act, type ReactNode } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"

const swr = vi.hoisted(() => ({
  data: undefined as unknown,
  error: undefined as unknown,
  key: null as unknown,
  load: null as null | (() => Promise<unknown>),
  isLoading: false,
}))
vi.mock("swr", () => ({
  default: (key: unknown, load: () => Promise<unknown>) => {
    swr.key = key
    swr.load = load
    return { data: swr.data, error: swr.error, isLoading: swr.isLoading, mutate: vi.fn() }
  },
}))
vi.mock("next/link", () => ({ default: ({ children, href, className }: { children: ReactNode; href: string; className?: string }) => <a href={href} className={className}>{children}</a> }))
const api = vi.hoisted(() => ({ progress: vi.fn(), goals: vi.fn(), evidence: vi.fn() }))
vi.mock("@/lib/api", () => ({ objectivesApi: { progress: api.progress } }))
vi.mock("@/lib/goals-list", () => ({ fetchGoalList: api.goals }))
vi.mock("@/lib/intelligence-evidence-api", () => ({ intelligenceEvidenceApi: { evidenceRecommendations: api.evidence } }))

import type { PlayListItem } from "@/lib/api"
import { TopRecommendations } from "@/components/plays/top-recommendations"

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
let root: Root | undefined
let host: HTMLDivElement
afterEach(async () => {
  if (root) await act(async () => root?.unmount())
  root = undefined
  host?.remove()
  swr.data = undefined
  swr.error = undefined
})
const IDENTITY = { userId: "u1", workspace: JSON.stringify(["org-a", "production"]), key: "u1|org-a" }
const SCOPE = { orgId: "org-a", environment: "production", isCurrent: () => true }
async function render(plays: PlayListItem[] | undefined, scope: typeof SCOPE | null = SCOPE) {
  host = document.createElement("div")
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root?.render(<TopRecommendations plays={plays} identity={IDENTITY} scope={scope ?? undefined} />))
  return host.textContent ?? ""
}

const sla: PlayListItem = {
  play: { key: "sla-rescue", name: "SLA Rescue", version: "1", objective: "Warns before breach", executable: true, executionAuthority: "c" },
  readiness: { play_key: "sla-rescue", dependency_status: "AVAILABLE", observe_ready: true, recommend_ready: true, act_with_approval_ready: true, act_within_policy_ready: false, blockers: [], connector_groups: [{ status: "AVAILABLE", vendors: ["freshservice"] }] } as PlayListItem["readiness"],
  workflowBindings: [],
  workflowBindingCount: 0,
  installation: null,
}

describe("Plays → Top recommendations", () => {
  it("is keyed by the active workspace, and reads nothing without one", async () => {
    await render([sla])
    expect(swr.key).toEqual(["play-recommendations", IDENTITY.key])
    await act(async () => root?.unmount())
    root = undefined
    host.remove()
    await render([sla], null)
    expect(swr.key).toBeNull()
  })

  it("reads goals, their plans and the evidence with the active workspace", async () => {
    api.goals.mockResolvedValue([{ id: "g1", objective: "Grow", category: "objective", status: "active" }, { id: "g2", objective: "Old", category: "legacy", status: "active" }])
    api.progress.mockResolvedValue({ statement: "Grow", plan: [], metricKey: "revenue", target: 10, period: "month", current: 4 })
    api.evidence.mockResolvedValue({ recommendations: [] })
    await render([sla])
    await swr.load!()
    expect(api.goals).toHaveBeenCalledWith(SCOPE)
    expect(api.progress).toHaveBeenCalledTimes(1)
    expect(api.progress).toHaveBeenCalledWith("g1", SCOPE)
    expect(api.evidence).toHaveBeenCalledWith(SCOPE)
  })

  it("shows why, the three readiness states and one next step", async () => {
    swr.data = { goals: [{ goalId: "g1", statement: "Reduce SLA breaches", plan: [{ playKey: "sla-rescue", name: "SLA Rescue", why: "Warns before breach", status: "ready", movesPrimary: true }] }], evidence: [], goalsUnread: 0, evidenceUnavailable: false }
    const text = await render([sla])
    expect(text).toContain("Moves the main number of “Reduce SLA breaches”.")
    expect(text).toContain("Connected")
    expect(text).toContain("Not installed")
    expect(text).toContain("Not on")
    const next = [...host.querySelectorAll("a")].find((a) => a.textContent?.startsWith("Set up in Observe"))
    expect(next?.getAttribute("href")).toBe("/plays/sla-rescue")
    expect(next?.textContent).toContain("for SLA Rescue")
    expect(text).toContain("Nothing runs until you set it up and approve.")
  })

  it("is honest when there is nothing to recommend, and when a source could not be read", async () => {
    swr.data = { goals: [], evidence: [], goalsUnread: 2, evidenceUnavailable: true }
    const text = await render([sla])
    expect(text).toContain("No recommendations yet.")
    expect(host.querySelector('a[href="/goals"]')?.textContent).toBe("Open goals")
    expect(host.querySelector('a[href="/goals/new"]')).toBeNull()
    expect(text).toContain("Couldn’t read the plan for 2 goals.")
    expect(text).toContain("Evidence from your connected systems isn’t available right now")
  })

  it("features one recommendation, then groups the rest by goal without repeating the goal", async () => {
    const many = Array.from({ length: 7 }, (_, i) => ({ playKey: `p${i}`, name: `Play ${i}`, why: "", status: "ready", movesPrimary: true }))
    swr.data = { goals: [{ goalId: "g1", statement: "Grow", plan: many }], evidence: [], goalsUnread: 0, evidenceUnavailable: false }
    const text = await render([sla])
    expect(host.querySelectorAll(".tr-feature")).toHaveLength(1)
    const group = host.querySelector('.tr-group[data-kind="goal"]')!
    expect(group.querySelector("h3")?.textContent).toBe("Grow")
    expect(group.querySelectorAll(".tr-row")).toHaveLength(3)
    expect(text.match(/“Grow”/g)?.length ?? 0).toBeLessThanOrEqual(1)
    const more = [...group.querySelectorAll("button")].find((b) => b.textContent === "Show 3 more")!
    expect(more.getAttribute("aria-expanded")).toBe("false")
    await act(async () => more.click())
    expect(group.querySelectorAll(".tr-row")).toHaveLength(6)
  })

  it("says a set-up state every row shares once, and the featured card doesn't repeat itself", async () => {
    const copy = (key: string, name: string): PlayListItem => ({ ...sla, play: { ...sla.play, key, name }, readiness: { ...sla.readiness, play_key: key } })
    const plan = ["sla-rescue", "a", "b", "c"].map((k) => ({ playKey: k, name: k, why: "", status: "ready", movesPrimary: true }))
    swr.data = { goals: [{ goalId: "g1", statement: "Grow", plan }], evidence: [], goalsUnread: 0, evidenceUnavailable: false }
    await render([sla, copy("a", "A"), copy("b", "B"), copy("c", "C")])
    const group = host.querySelector('.tr-group[data-kind="goal"]')!
    expect(group.querySelector(".tr-shared")?.textContent).toBe("All connected · none installed")
    expect(group.querySelectorAll(".tr-ready")).toHaveLength(0)
    const feature = host.querySelector(".tr-feature")!
    expect(feature.querySelectorAll(".tr-track").length).toBeLessThanOrEqual(1)
    expect(feature.querySelector("details")).toBeNull()
  })

  it("labels library picks as general, never as evidence-based advice", async () => {
    swr.data = { goals: [{ goalId: "g1", statement: "Grow", plan: [{ playKey: "other", name: "Other", why: "", status: "ready", movesPrimary: true }] }], evidence: [], goalsUnread: 0, evidenceUnavailable: false }
    await render([sla])
    const library = host.querySelector('.tr-group[data-kind="library"]')!
    expect(library.textContent).toContain("General suggestions. Not based on your goals or data.")
    expect(library.textContent).toContain("SLA Rescue")
    expect(library.textContent).not.toContain("Evidence:")
  })

  it("shows evidence strength and keeps it apart from goals", async () => {
    swr.data = {
      goals: [],
      evidence: [{ id: "e1", title: "Shared customers", description: "Records share a key.", kind: "x", sources: [{ connector_id: "hubspot", object_type: "c", external_id: "1" }], recommended_play_key: "sla-rescue", advisory_only: true, approval_required: true, business_impact: null, outcome_verified: false, finding: { evidence_strength: "candidate", record_count: 3 } }],
      goalsUnread: 0,
      evidenceUnavailable: false,
    }
    const text = await render([sla])
    expect(text).toContain("Evidence in your systems")
    expect(text).not.toMatch(/nexus/i)
    expect(text).toContain("Possible match across 3 records in 1 connected system. Not confirmed yet.")
    expect(text).toContain("Any change it proposes waits for your approval.")
  })

  it("waits for the Play catalog before ranking", async () => {
    swr.data = { goals: [], evidence: [], goalsUnread: 0, evidenceUnavailable: false }
    const text = await render(undefined)
    expect(text).toContain("Loading recommendations")
  })
})
