// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { AgentJob } from "@companion/api"
import type { Approval } from "@web/components/approvals/decision-queue/model"
import { toAssignment } from "@companion/model"
import { Today, recentResults, weekLine } from "../screens/Today"
import { AccountSheet } from "../ui/AccountSheet"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let host: HTMLDivElement
let root: Root
beforeEach(() => { host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
afterEach(() => { act(() => root.unmount()); host.remove() })
const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes(text) || b.getAttribute("aria-label") === text) as HTMLButtonElement | undefined
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
const tile = (label: string) => [...host.querySelectorAll(".td-tile")].find((t) => t.textContent?.includes(label))

const job = (jobId: string, status: string, objective: string, extra: Record<string, unknown> = {}, finishedAt: string | null = null): AgentJob => ({
  jobId, kind: "agent_task", status, error: null, finishedAt, createdAt: "2026-12-10T08:00:00Z",
  result: { agent_id: "ag-1", agent_name: "Ava", task: { description: objective }, ...extra },
})
const JOBS = [
  job("j1", "running", "Northwind outreach"),
  job("j2", "running", "Q4 notes"),
  job("j3", "failed", "Reconcile invoices"),
  job("j4", "completed", "Sent intro email", {}, "2026-12-10T09:00:00Z"),
  job("j5", "completed", "Enriched 18 leads", {}, "2026-12-10T10:00:00Z"),
  job("j6", "completed", "Older result", {}, "2026-12-09T10:00:00Z"),
  job("j7", "completed", "Oldest result", {}, "2026-12-08T10:00:00Z"),
  job("j8", "completed", "Needs a decision", { requires_approval: true }),
]
const approvals = (n: number) => Array.from({ length: n }, (_, i) => ({ id: `a${i}` })) as unknown as Approval[]
const api = (over: Partial<Record<"approvals" | "jobs" | "weekTotals", () => Promise<unknown>>> = {}) => ({
  approvals: vi.fn(over.approvals ?? (async () => approvals(2))),
  jobs: vi.fn(over.jobs ?? (async () => JOBS)),
  weekTotals: vi.fn(over.weekTotals ?? (async () => ({ hoursSaved: 6.5, completed: 14 }))),
}) as never

describe("Today helpers", () => {
  it("says only the week's totals Core sent", () => {
    expect(weekLine({ hoursSaved: 6.4, completed: 14 })).toBe("14 tasks done · about 6 hours saved this week")
    expect(weekLine({ hoursSaved: null, completed: 1 })).toBe("1 task done this week")
    expect(weekLine({ hoursSaved: 1, completed: null })).toBe("about 1 hour saved this week")
    expect(weekLine({ hoursSaved: 0.2, completed: null })).toBe("under an hour saved this week")
    expect(weekLine({ hoursSaved: 0, completed: 0 })).toBe("0 tasks done · about 0 hours saved this week")
    expect(weekLine({ hoursSaved: null, completed: null })).toBeNull()
  })
  it("recent results are finished work only, newest first, three at most", () => {
    const r = recentResults(JOBS.map(toAssignment))
    expect(r.map((a) => a.title)).toEqual(["Enriched 18 leads", "Sent intro email", "Older result"])
  })
})

describe("Today", () => {
  it("counts from Core, opens the right tab, and lists recent results", async () => {
    const onTab = vi.fn()
    await act(async () => root.render(<Today api={api()} name="Sam Rivera" stillCurrent={() => true} onTab={onTab} onBack={() => {}} />))
    await flush()
    expect(document.activeElement?.id).toBe("today-heading")
    expect(tile("Approvals waiting")?.textContent).toContain("2")
    expect(tile("Running now")?.textContent).toContain("2")
    expect(tile("Needs attention")?.textContent).toContain("1")
    expect(host.textContent).toContain("14 tasks done · about 7 hours saved this week")
    // Each result says who did it and that it's done.
    const first = host.querySelector(".td-results li")!
    expect(first.querySelector(".av")?.textContent).toBe("A")
    expect(first.querySelector(".pill")?.textContent).toBe("Done")
    await act(async () => button("Review 2 approvals")!.click())
    expect(onTab).toHaveBeenLastCalledWith("approvals")
    expect(host.textContent).toContain("Enriched 18 leads")
    expect(host.textContent).not.toContain("Oldest result")
    // A result still waiting on a person isn't a result.
    expect(host.querySelector(".td-results")?.textContent).not.toContain("Needs a decision")
    await act(async () => (tile("Approvals waiting") as HTMLButtonElement).click())
    expect(onTab).toHaveBeenLastCalledWith("approvals")
    await act(async () => (tile("Needs attention") as HTMLButtonElement).click())
    expect(onTab).toHaveBeenLastCalledWith("assignments")
    await act(async () => button("Ask Gravitre")!.click())
    expect(onTab).toHaveBeenLastCalledWith("ask")
  })

  it("a count Core didn't send is a dash, with the reason, never zero", async () => {
    await act(async () => root.render(<Today api={api({ approvals: async () => { throw new Error("Network down") }, weekTotals: async () => { throw new Error("x") } })} name={null} stillCurrent={() => true} onTab={() => {}} onBack={() => {}} />))
    await flush()
    expect(tile("Approvals waiting")?.textContent).toContain("–")
    expect(tile("Approvals waiting")?.textContent).not.toContain("0")
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("Approvals couldn't be loaded")
    expect(tile("Running now")?.textContent).toContain("2")
    expect(host.textContent).not.toContain("this week")
  })

  it("assignments failing hides their counts and results, not the approvals", async () => {
    await act(async () => root.render(<Today api={api({ jobs: async () => { throw new Error("x") } })} name={null} stillCurrent={() => true} onTab={() => {}} onBack={() => {}} />))
    await flush()
    expect(tile("Approvals waiting")?.textContent).toContain("2")
    expect(tile("Running now")?.textContent).toContain("–")
    expect(tile("Needs attention")?.textContent).toContain("–")
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("Assignments couldn't be loaded")
    expect(host.querySelector(".td-results")).toBeNull()
  })

  it("ignores answers that arrive after a workspace switch", async () => {
    let current = true
    let release!: () => void
    const slow = api({ approvals: () => new Promise((r) => { release = () => r(approvals(9)) }) })
    await act(async () => root.render(<Today api={slow} name={null} stillCurrent={() => current} onTab={() => {}} onBack={() => {}} />))
    current = false
    await act(async () => release())
    await flush()
    expect(tile("Approvals waiting")?.textContent).not.toContain("9")
  })

  it("nothing waiting or running is said plainly", async () => {
    await act(async () => root.render(<Today api={api({ approvals: async () => [], jobs: async () => [] })} name={null} stillCurrent={() => true} onTab={() => {}} onBack={() => {}} />))
    await flush()
    expect(host.textContent).toContain("Nothing needs a decision right now.")
    expect(host.textContent).toContain("No finished work yet.")
  })

  it("the account sheet opens Today", async () => {
    const onOpen = vi.fn()
    await act(async () => root.render(<AccountSheet me={null} workspace="Acme" role="admin" onSignOut={() => {}} onClose={() => {}} onOpen={onOpen} />))
    await act(async () => button("Today")!.click())
    expect(onOpen).toHaveBeenCalledWith("today")
  })
})
