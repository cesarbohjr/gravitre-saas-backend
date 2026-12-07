// @vitest-environment jsdom
import React, { act, type ReactNode } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"

const state = vi.hoisted(() => ({ data: undefined as unknown, redirect: vi.fn((to: string) => { throw new Error(`REDIRECT ${to}`) }) }))
vi.mock("swr", () => ({ default: () => ({ data: state.data, error: undefined, isLoading: false, mutate: vi.fn() }) }))
vi.mock("next/navigation", () => ({ useParams: () => ({ id: "goal-1" }), redirect: state.redirect }))
vi.mock("next/link", () => ({ default: ({ children, href }: { children: ReactNode; href: string }) => <a href={href}>{children}</a> }))
vi.mock("@/components/gravitre/ai-workspace-provider", () => ({ usePublishGravitreAISelection: vi.fn() }))
vi.mock("@/components/intelligence/ask-gravitre-summon-button", () => ({ AskGravitreSummonButton: () => null }))
vi.mock("@/components/gravitre/app-shell", () => ({ AppShell: ({ children }: { children: ReactNode }) => <main>{children}</main> }))
vi.mock("@/components/gravitre/nodus-product", () => ({ GravitrePageHeader: ({ title }: { title: string }) => <h1>{title}</h1> }))
vi.mock("@/components/goals/goal-linked-progress", () => ({ GoalLinkedProgress: () => null }))
vi.mock("@/components/goals/objective-goal-page", () => ({ ObjectiveGoalPage: ({ objectiveId }: { objectiveId: string }) => <section data-testid="objective-goal">{objectiveId}</section> }))

import GoalDetailPage from "@/app/(app)/goals/[id]/page"
import LegacyObjective from "@/app/(app)/objectives/[objectiveId]/page"
import LegacyNewObjective from "@/app/(app)/objectives/new/page"

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
let root: Root | undefined
let host: HTMLDivElement
afterEach(async () => {
  if (root) await act(async () => root?.unmount())
  root = undefined
  host?.remove()
})
async function render() {
  host = document.createElement("div")
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root?.render(<GoalDetailPage />))
}

describe("Goals is the destination; objectives stay Core's record", () => {
  it("shows verified progress for a goal Core keeps as an objective", async () => {
    state.data = { goal: { id: "goal-1", objective: "Reduce SLA breaches", category: "objective" } }
    await render()
    expect(host.querySelector('[data-testid="objective-goal"]')?.textContent).toBe("goal-1")
  })

  it("keeps the milestone view for other goals", async () => {
    state.data = { goal: { id: "goal-1", objective: "Ship the launch", category: "growth" }, milestoneStatus: [] }
    await render()
    expect(host.querySelector('[data-testid="objective-goal"]')).toBeNull()
    expect(host.textContent).toContain("Plan milestones")
  })

  it("redirects old objective links to the Goal, keeping what was typed", async () => {
    await expect(LegacyObjective({ params: Promise.resolve({ objectiveId: "obj 1" }) })).rejects.toThrow("REDIRECT /goals/obj%201")
    await expect(LegacyNewObjective({ searchParams: Promise.resolve({ statement: "Book 40 meetings", target: "40" }) })).rejects.toThrow(
      "REDIRECT /goals/new?statement=Book+40+meetings&target=40",
    )
    await expect(LegacyNewObjective({ searchParams: Promise.resolve({}) })).rejects.toThrow("REDIRECT /goals/new")
  })
})
