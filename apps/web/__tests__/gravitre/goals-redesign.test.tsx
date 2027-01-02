// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { DemoAssignment } from "@/lib/demo-assignments"
import type { GoalRecord } from "@/lib/goals-list"
import {
  findRelatedAssignment,
  goalMetrics,
  goalMeasure,
  goalMetrics,
  goalSetupChecklist,
  goalStrengthChecks,
  relatedWorkSummary,
} from "@/lib/goal-insights"

const state = vi.hoisted(() => ({
  fetch: vi.fn(),
  mutate: vi.fn(),
  entries: {} as Record<string, { data?: unknown; error?: Error; isLoading?: boolean }>,
  admin: false,
  lost: false,
  signingIn: false,
}))
// Scoped keys are [name, user, workspace, ...]: look entries up by name (and goal ids for progress).
const entryKey = (key: unknown) =>
  typeof key === "string"
    ? key
    : Array.isArray(key) && typeof key[0] === "string"
      ? key[0] === "goals-progress"
        ? `goals-progress:${key[3]}`
        : key[0]
      : JSON.stringify(key)
vi.mock("swr", () => ({
  default: (key: unknown) => ({
    ...(key ? state.entries[entryKey(key)] : {}),
    mutate: state.mutate,
  }),
}))
vi.mock("@/lib/use-approval-workspace", () => ({
  useApprovalWorkspace: () => ({
    identity: state.lost ? null : { userId: "u1", workspace: '["org-1","production"]', key: "k" },
    loading: state.signingIn, signedIn: true, signedInAs: "u1",
  }),
  useActiveWorkspaceScope: () => ({ isCurrent: () => true, scope: { orgId: "org-1", environment: "production" } }),
}))
vi.mock("@/lib/use-workspace-lookup", () => ({ useWorkspaceLookup: () => ({ orgId: "org-1", retry: vi.fn() }) }))
vi.mock("@/lib/use-org-admin", () => ({ useOrgAdmin: () => ({ isAdmin: state.admin, showAdmin: state.admin, confirmed: true }) }))
vi.mock("@/lib/fetcher", () => ({ apiFetch: state.fetch, fetcher: vi.fn(), ApiError: Error }))
vi.mock("@/lib/api", () => ({
  connectorsApi: { list: vi.fn() },
  agentsApi: { list: vi.fn() },
  workflowsApi: { fromGoal: vi.fn() },
  objectivesApi: { progress: vi.fn() },
}))
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/goals",
  useSearchParams: () => new URLSearchParams(),
}))
vi.mock("@/lib/auth-context", () => ({
  useAuth: () => ({ user: { id: "u1", user_metadata: { full_name: "Ada Lovelace" } } }),
}))
vi.mock("@/components/gravitre/app-shell", () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock("@/components/ui/dropdown-menu", () => {
  const Box = ({ children }: { children: React.ReactNode }) => <div>{children}</div>
  return {
    DropdownMenu: Box,
    DropdownMenuTrigger: Box,
    DropdownMenuContent: Box,
    DropdownMenuSeparator: () => null,
    DropdownMenuItem: ({ children, onSelect }: { children: React.ReactNode; onSelect?: () => void }) => (
      <button data-menu-item onClick={() => onSelect?.()}>
        {children}
      </button>
    ),
  }
})
vi.mock("@/components/ui/dialog", () => {
  const Box = ({ children }: { children: React.ReactNode }) => <div>{children}</div>
  return {
    Dialog: ({ open, children }: { open: boolean; children: React.ReactNode }) =>
      open ? <div data-dialog>{children}</div> : null,
    DialogContent: Box,
    DialogTitle: Box,
    DialogHeader: Box,
    DialogDescription: Box,
    DialogFooter: Box,
  }
})

import GoalsPage from "@/app/(app)/goals/page"
import { GoalWorkflowWizard } from "@/components/gravitre/goal-workflow-wizard"
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const draft: GoalRecord = {
  id: "g1",
  objective: "Get 100 MSP leads into HubSpot",
  department: "Sales",
  priority: "medium",
  frequency: "once",
  status: "draft",
  successMetrics: { metric: "MSP leads", start: 0, target: 100, owner: { id: "u1", name: "Ada Lovelace" } },
  createdAt: "2026-10-08T10:00:00Z",
}
const active: GoalRecord = {
  id: "g2",
  objective: "Reduce overdue invoices",
  department: "Finance",
  priority: "high",
  frequency: "weekly",
  status: "active",
  successMetrics: { dueDate: "2026-12-31" },
  createdAt: "2026-10-01T10:00:00Z",
}
function assignment(over: Partial<DemoAssignment>): DemoAssignment {
  return {
    id: "job-1",
    title: "Add MSP companies to the MSP prospect list",
    brief: "Find MSP leads and add them",
    agent: { name: "Lead Enrichment Coordinator", role: "AI Agent", gradient: "", icon: (() => null) as never },
    status: "failed",
    progress: Number.NaN,
    steps: [],
    createdAt: "2026-08-01T10:00:00Z",
    createdAtIso: "2026-08-01T10:00:00Z",
    outputTypes: [],
    destination: "Review",
    blocker: "Apollo search needs a plan with API access",
    ...over,
  }
}

describe("goal insights", () => {
  it("derives the setup checklist from real fields", () => {
    expect(goalSetupChecklist(draft).map((i) => i.done)).toEqual([true, true, false, false])
    expect(goalSetupChecklist(active).map((i) => i.done)).toEqual([true, true, true, true])
  })
  it("shows a draft's starting value but never invents progress for active goals", () => {
    const d = goalMeasure(draft)
    expect(d.current).toBe(0)
    expect(d.target).toBe(100)
    expect(d.percent).toBe(0)
    expect(d.stateLabel).toBe("Not started")
    expect(d.dueLabel).toBe("Due date not set")
    const a = goalMeasure(active)
    expect(a.current).toBeNull()
    expect(a.percent).toBeNull()
    expect(a.stateLabel).toBe("Progress not reported")
    expect(goalMeasure({ ...active, successMetrics: { start: 10, target: 30 } }, 20).percent).toBe(50)
  })
  it("reads an objective contract's absolute target, never its relative request", () => {
    const objective = (target: unknown) =>
      goalMetrics({ ...active, successMetrics: { contract: { metricKey: "won_revenue", target } } })
    expect(objective({ value: 115000, requested: 15, relative: true, period: "month" }).target).toBe(115000)
    // "+15%" with no verified baseline: value is null, so the target stays unset rather than 15.
    expect(objective({ value: null, requested: 15, relative: true, period: "month" }).target).toBeNull()
    expect(objective(42).target).toBe(42)
    expect(objective({ value: 1 }).isObjective).toBe(true)
  })
  it("matches related assignments only on shared key terms", () => {
    expect(findRelatedAssignment(draft, [assignment({})])?.id).toBe("job-1")
    expect(findRelatedAssignment(draft, [assignment({ title: "Weekly finance summary", brief: "Summarise cash" })])).toBeNull()
    expect(relatedWorkSummary(assignment({}))).toContain("It stopped: Apollo search needs a plan")
  })
  it("computes the strong goal checks from text and measure fields", () => {
    expect(goalStrengthChecks({ objective: "Get leads" }).map((c) => c.ok)).toEqual([false, false, false])
    expect(goalStrengthChecks({ objective: "Get 100 MSP leads by Dec 31" }).map((c) => c.ok)).toEqual([true, true, true])
    expect(goalStrengthChecks({ objective: "Get more MSP leads", target: "100", dueDate: "2026-12-31" }).every((c) => c.ok)).toBe(true)
  })
})

let root: Root
let host: HTMLDivElement
beforeEach(() => {
  vi.clearAllMocks()
  state.admin = false
  state.entries = {}
  host = document.createElement("div")
  document.body.append(host)
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
})
const render = (el: React.ReactNode) => act(() => root.render(el))
const buttons = () => [...host.querySelectorAll("button")]
const byText = (label: string) => {
  const found = buttons().find((b) => b.textContent?.trim() === label)
  if (!found) throw new Error(`Missing button: ${label}`)
  return found
}
const click = async (label: string) => {
  await act(async () => byText(label).click())
}
function type(selector: string, value: string) {
  const input = host.querySelector(selector) as HTMLInputElement | HTMLTextAreaElement
  act(() => {
    Object.getOwnPropertyDescriptor(
      input instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, value)
    input.dispatchEvent(new Event("input", { bubbles: true }))
  })
}
const response = (body: unknown, ok = true) => ({ ok, json: async () => body })

describe("objective contract target", () => {
  it("reads an objective contract's absolute target, never its relative request", () => {
    const objective = (target: unknown) =>
      goalMetrics({ ...active, successMetrics: { contract: { metricKey: "won_revenue", target } } })
    expect(objective({ value: 115000, requested: 15, relative: true, period: "month" }).target).toBe(115000)
    // "+15%" with no verified baseline: value is null, so the target stays unset rather than 15.
    expect(objective({ value: null, requested: 15, relative: true, period: "month" }).target).toBeNull()
    expect(objective(42).target).toBe(42)
  })
})

describe("Goals page", () => {
  it("shows live status counts, filters by tab and shows related work with a link", async () => {
    state.entries["goals-list"] = { data: [draft, active] }
    state.entries["assignments-list"] = { data: [assignment({})] }
    render(<GoalsPage />)
    const tabs = host.querySelectorAll('nav[aria-label="Goal status"] button')
    expect([...tabs].map((t) => t.textContent)).toEqual(["1Active", "1Draft", "0Paused", "0Completed", "0Cancelled"])
    // Active is the default tab when something is active. Active means approved, not proven.
    expect(host.textContent).not.toContain("In motion")
    expect(host.textContent).not.toContain("Every run moves the number")
    expect(host.textContent).toContain("Reduce overdue invoices")
    expect(host.textContent).not.toContain("Get 100 MSP leads into HubSpot")
    expect(host.textContent).toContain("Due Dec 31, 2026")
    await act(async () => (tabs[1] as HTMLButtonElement).click())
    expect(host.textContent).toContain("Get 100 MSP leads into HubSpot")
    expect(host.textContent).toContain("Owned by Ada · Runs once")
    expect(host.textContent).toContain("2 of 4")
    expect(host.textContent).toContain("Related work")
    expect(host.querySelector('a[href="/assignments/job-1"]')).not.toBeNull()
    expect(host.textContent).not.toContain("Link it to this goal")
    expect(host.querySelector('a[href="/marketplace/assets"]')?.textContent).toContain("See all in Explore")
  })
  it("says so when the workspace is lost while the page is open, and only once sign-in is known", () => {
    state.lost = true
    state.signingIn = true
    render(<GoalsPage />)
    expect(host.querySelector('[aria-label="Loading goals"]')).not.toBeNull()
    state.signingIn = false
    render(<GoalsPage />)
    expect(host.textContent).toContain("No workspace found")
    expect(host.querySelector('[aria-label="Loading goals"]')).toBeNull()
    state.lost = false
  })
  it("hides the related work callout when nothing real matches", () => {
    state.entries["goals-list"] = { data: [draft] }
    state.entries["assignments-list"] = { data: [assignment({ title: "Close the books", brief: "Month end" })] }
    render(<GoalsPage />)
    expect(host.textContent).toContain("Get 100 MSP leads into HubSpot")
    expect(host.textContent).not.toContain("Related work")
  })
  it("opens the New goal flow prefilled from a template", async () => {
    state.entries["goals-list"] = { data: [] }
    render(<GoalsPage />)
    expect(host.textContent).toContain("No goals yet")
    const card = buttons().find((b) => b.textContent?.includes("Reduce overdue invoices"))!
    await act(async () => card.click())
    expect((host.querySelector("#goal-objective") as HTMLTextAreaElement).value).toBe("Reduce overdue invoices")
    expect((host.querySelector("#goal-metric") as HTMLInputElement).value).toBe("Overdue invoices")
    expect(host.querySelector('img[src="/illustrations/roster-finance.svg"]')).not.toBeNull()
  })
  it("pauses an active goal through the goal API", async () => {
    state.entries["goals-list"] = { data: [active] }
    state.fetch.mockResolvedValue(response({ goal: { ...active, status: "paused" } }))
    render(<GoalsPage />)
    await click("Pause goal")
    expect(state.fetch).toHaveBeenCalledWith(
      "/api/goals/g2",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ status: "paused" }),
        workspaceScope: expect.objectContaining({ orgId: "org-1", environment: "production" }),
      }),
    )
  })

  const measuredGoal = (id: string, over: Partial<GoalRecord> = {}) =>
    ({ ...active, id, category: "objective", successMetrics: { contract: { metricKey: "meetings_booked", target: { value: 34 } } }, ...over }) as GoalRecord
  const progressOf = (over: Record<string, unknown> = {}) => ({
    metricKey: "meetings_booked", current: 19, target: 34, remaining: 15, metrics: [],
    attributedToObjective: { meetings_booked: 3 }, attributionStatus: "available", actionsAwaitingVerification: 4, plan: [],
    linkedRecords: { status: "available", runs: [], truncated: false }, ...over,
  })

  it("opens measured goals in Goals, never in a separate Objectives destination, with no lifecycle actions", () => {
    state.entries["goals-list"] = { data: [measuredGoal("g3")] }
    state.entries["goals-progress:g3"] = { data: { g3: { state: "loaded", progress: progressOf() } } }
    render(<GoalsPage />)
    expect(host.querySelector('a[href^="/objectives"]')).toBeNull()
    expect(host.querySelector('a[href="/goals/new"]')).toBeNull()
    const row = host.querySelector(".go-row")!
    expect(row.textContent).toContain("19of 34")
    // Core 3974b89f: an action can be credited on one measurement and still owe another, so "awaiting" never
    // claims the action is uncounted (goal-progress-read-contract: "Still being confirmed").
    expect(row.textContent).toContain("4 actions still being confirmed")
    expect(row.textContent).not.toContain("awaiting confirmation, not counted")
    expect(row.querySelector('[role="meter"]')?.getAttribute("aria-valuenow")).toBe("56")
    // Core has no lifecycle route for these goals: no pause, complete, cancel or edit.
    const items = [...row.querySelectorAll("[data-menu-item]")].map((b) => b.textContent)
    expect(items).toEqual(["Open goal"])
    expect(row.textContent).not.toContain("Pause goal")
    expect(row.textContent).not.toContain("Edit goal")
  })

  it.each([
    ["partial", { measurementsAwaitingVerification: 1, measurementsClosedWithoutCredit: 0, actionsAwaitingVerification: 1 }, "1 result still being confirmed", ["not counted"]],
    ["terminal no-credit", { measurementsAwaitingVerification: 0, measurementsClosedWithoutCredit: 2, actionsAwaitingVerification: 0 }, "2 results closed, not counted", ["still being confirmed"]],
    ["fully credited", { measurementsAwaitingVerification: 0, measurementsClosedWithoutCredit: 0, actionsAwaitingVerification: 0 }, "Verified", ["still being confirmed", "not counted"]],
  ])("row shows Core's %s measurement state on its own (907b6b3c1)", (_name, counts, shown, absent) => {
    state.entries["goals-list"] = { data: [measuredGoal("g3")] }
    state.entries["goals-progress:g3"] = { data: { g3: { state: "loaded", progress: progressOf(counts) } } }
    render(<GoalsPage />)
    const line = host.querySelector(".go-row .go-sub2")!.textContent ?? ""
    expect(line).toBe(shown)
    for (const text of absent) expect(line).not.toContain(text)
  })

  it("counts like with like and never counts an unknown total as zero", () => {
    state.entries["goals-list"] = { data: [measuredGoal("g3"), measuredGoal("g4"), measuredGoal("g5"), active] }
    state.entries["goals-progress:g3,g4,g5"] = {
      data: {
        g3: { state: "loaded", progress: progressOf() },
        g4: { state: "loaded", progress: progressOf({ attributionStatus: "unavailable", attributedToObjective: { meetings_booked: 0 }, actionsAwaitingVerification: 0 }) },
        g5: { state: "loaded", progress: progressOf({ attributedToObjective: { meetings_booked: 0 }, actionsAwaitingVerification: 1 }) },
      },
    }
    state.entries["/api/approvals"] = { data: { approvals: [{ id: "a1", title: "Send 6 follow-ups", requestedBy: "Follow up on warm replies", status: "pending" }] } }
    render(<GoalsPage />)
    const stats = [...host.querySelectorAll(".go-stats > div")].map((d) => d.querySelector("dt")?.textContent + "=" + d.querySelector("dd")?.firstChild?.textContent)
    expect(stats).toEqual(["Measured goals=3", "Goals with verified progress=1", "Actions being confirmed=5", "Need a number=1"])
    expect(host.querySelector(".go-stats")?.textContent).toContain("1 not verified yet")
    const unmeasured = [...host.querySelectorAll(".go-row")].find((r) => r.querySelector(`a[href="/goals/${active.id}"]`))!
    expect(unmeasured.textContent).toContain("Needs a number")
    // Core can't make an active legacy goal measurable: no promise of it.
    expect(unmeasured.querySelector(".go-next-a")?.textContent).toBe("Open goal")
    const wait = host.querySelector(".go-wait")!
    expect(wait.textContent).toContain("1 decision")
    expect(wait.querySelector('a[href="/approvals?id=a1"]')?.textContent).toBe("Send 6 follow-ups")
  })

  it("offers to make a draft measurable to owners and admins only", () => {
    state.entries["goals-list"] = { data: [{ ...draft, updatedAt: "2026-12-01T10:00:00Z" }] }
    render(<GoalsPage />)
    expect(host.textContent).not.toContain("Make it measurable")

    state.admin = true
    render(<GoalsPage />)
    const row = host.querySelector(".go-row")!
    expect(row.querySelector(".go-next-a")?.textContent).toBe("Make it measurable")
  })
})

describe("New goal flow", () => {
  it("saves measure fields and owner, then approves the plan without claiming it ran", async () => {
    state.entries["goals/create/connectors"] = { data: { connectors: [] } }
    state.fetch
      .mockResolvedValueOnce(response({ goal: { id: "goal-new" } }))
      .mockResolvedValueOnce(
        response({
          planId: "plan-1",
          goalPlan: {
            id: "plan-1",
            proposedSteps: [{ id: "s1", title: "Find MSP companies" }],
            requiredConnectors: ["hubspot"],
            approvalGates: [{ stepId: "s1", phase: "pre-launch", required: true }],
          },
        }),
      )
      .mockResolvedValueOnce(response({ goal: { id: "goal-new", status: "active" } }))
    const saved = vi.fn()
    render(<GoalWorkflowWizard open onOpenChange={vi.fn()} onGoalSaved={saved} />)
    type("#goal-objective", "Get 100 MSP leads by Dec 31")
    type("#goal-metric", "MSP leads")
    type("#goal-target", "100")
    expect(host.textContent).toContain("Has a deadline.")
    await click("Sales")
    expect(host.querySelector('img[src="/illustrations/roster-sales.svg"]')).not.toBeNull()
    await click("Continue")
    await click("Generate plan")
    const body = JSON.parse(state.fetch.mock.calls[0][1].body)
    expect(body).toMatchObject({
      department: "Sales",
      status: "draft",
      successMetrics: { metric: "MSP leads", target: 100, owner: { name: "Ada Lovelace" } },
    })
    expect(host.textContent).toContain("Find MSP companies")
    expect(host.textContent).toContain("Approval")
    await click("Approve plan")
    expect(state.fetch.mock.calls[2][0]).toBe("/api/goals/goal-new")
    expect(JSON.parse(state.fetch.mock.calls[2][1].body)).toEqual({ status: "active" })
    // Approval only activates the goal; nothing has executed, so the UI must not say it has.
    expect(state.fetch).toHaveBeenCalledTimes(3)
    expect(host.textContent).toContain("Plan approved. Nothing has run yet.")
    expect(host.textContent).not.toMatch(/in motion/i)
    expect(host.querySelector('a[href="/goals/goal-new"]')).not.toBeNull()
    expect([...host.querySelectorAll("button")].some((b) => b.textContent === "Open workflow builder")).toBe(true)
  })
  it("ties a goal made from a briefing to it, and says when that didn't work", async () => {
    const template = { objective: "Send the 5 orders in time", briefing: { id: "b1", finding: "odoo:orders_at_risk" } }
    const close = vi.fn()
    state.fetch
      .mockResolvedValueOnce(response({ goal: { id: "goal-new" } }))
      .mockResolvedValueOnce({ ok: false, status: 503, json: async () => ({}) })
      .mockResolvedValueOnce(response({ goal: { id: "goal-new" } }))
      .mockResolvedValueOnce(response({ measured: null }))
    render(<GoalWorkflowWizard open onOpenChange={close} template={template} />)
    await click("Save draft")
    expect(state.fetch.mock.calls[1][0]).toBe("/api/goals/goal-new/measured")
    expect(JSON.parse(state.fetch.mock.calls[1][1].body)).toEqual({ briefingId: "b1", finding: "odoo:orders_at_risk" })
    expect(JSON.parse(state.fetch.mock.calls[0][1].body).successMetrics).not.toHaveProperty("briefing")
    expect(host.textContent).toContain("isn't tied to its briefing yet")
    expect(close).not.toHaveBeenCalled()
    await click("Save draft")
    expect(state.fetch.mock.calls[2][1].method).toBe("PATCH")
    expect(state.fetch).toHaveBeenCalledTimes(4)
    expect(close).toHaveBeenCalledWith(false)
  })
  it("lets a goal go on without the count when its briefing can't be used", async () => {
    const close = vi.fn()
    state.fetch
      .mockResolvedValueOnce(response({ goal: { id: "goal-new" } }))
      .mockResolvedValueOnce({ ok: false, status: 409, json: async () => ({ detail: "This briefing is more than a week old." }) })
      .mockResolvedValueOnce(response({ goal: { id: "goal-new" } }))
    render(<GoalWorkflowWizard open onOpenChange={close} template={{ objective: "Send them", briefing: { id: "b1", finding: "odoo:orders_at_risk" } }} />)
    await click("Save draft")
    expect(host.textContent).toContain("This briefing is more than a week old. You can carry on without the count.")
    await click("Save draft")
    expect(state.fetch).toHaveBeenCalledTimes(3)
    expect(close).toHaveBeenCalledWith(false)
  })
  it("continues setup on a saved goal with PATCH and keeps its contract", async () => {
    state.fetch.mockResolvedValueOnce(response({ goal: { id: "g1" } }))
    render(
      <GoalWorkflowWizard
        open
        onOpenChange={vi.fn()}
        initialGoal={{ ...draft, successMetrics: { ...draft.successMetrics, contract: { metricKey: "leads" } } }}
      />,
    )
    expect((host.querySelector("#goal-objective") as HTMLTextAreaElement).value).toBe(draft.objective)
    await click("Save draft")
    expect(state.fetch.mock.calls[0][0]).toBe("/api/goals/g1")
    const body = JSON.parse(state.fetch.mock.calls[0][1].body)
    expect(state.fetch.mock.calls[0][1].method).toBe("PATCH")
    expect(body.status).toBeUndefined()
    expect(body.successMetrics.contract).toEqual({ metricKey: "leads" })
  })
  it("refuses a non-numeric target without saving", async () => {
    render(<GoalWorkflowWizard open onOpenChange={vi.fn()} />)
    type("#goal-objective", "Grow signups")
    type("#goal-target", "lots")
    await click("Save draft")
    expect(state.fetch).not.toHaveBeenCalled()
    expect(host.textContent).toContain("Use a plain number")
  })
})
