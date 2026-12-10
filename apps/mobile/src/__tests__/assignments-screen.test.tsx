// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { AgentJob } from "@companion/api"
import { isUnconfirmed, jobScopeKey } from "@companion/recovery"
import { Assignments } from "../screens/Assignments"
import { allowApprove } from "./helpers/lock"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const jobScope = jobScopeKey("org-1", "production")
const job = (id: string, status: string, extra: Record<string, unknown> = {}): AgentJob => ({
  jobId: id,
  kind: "agent_run",
  status,
  result: { action_title: `Job ${id}`, ...extra },
  error: null,
  createdAt: "2026-12-09T10:00:00Z",
  finishedAt: null,
})
let jobs: AgentJob[] = []
let root: Root
let host: HTMLDivElement

function fakeApi(approveJob: () => Promise<void> = async () => {}, caps: string[] | null = ["approve_writes"]) {
  return {
    jobs: vi.fn(async () => jobs),
    approveJob: vi.fn(approveJob),
    rejectJob: vi.fn(async (_id: string, _r: string) => {}),
    pauseJob: vi.fn(async () => {}),
    capabilities: vi.fn(async () => (caps ? { role: "member", capabilities: caps } : null)),
  }
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
const buttons = () => [...host.querySelectorAll("button")]
const button = (label: string) => buttons().find((b) => b.textContent === label) as HTMLButtonElement | undefined
const render = async (api: ReturnType<typeof fakeApi>, extra: Record<string, unknown> = {}) => {
  await act(async () => root.render(<Assignments api={api} jobScope={jobScope} stillCurrent={() => true} confirmApprove={allowApprove} initiallyOnline {...extra} />))
  await flush()
}
const openTitled = async (title: string) => {
  const card = [...host.querySelectorAll(".ap-row")].find((b) => b.textContent?.includes(title)) as HTMLButtonElement
  await act(async () => card.click())
}

beforeEach(() => {
  localStorage.clear()
  host = document.createElement("div")
  document.body.append(host)
  root = createRoot(host)
  jobs = [job("done-1", "completed"), job("wait-1", "completed", { requires_approval: true }), job("run-1", "running")]
})
afterEach(() => { act(() => root.unmount()); host.remove() })

describe("mobile Assignments", () => {
  it("lists waiting first and never offers a decision in the list", async () => {
    await render(fakeApi())
    const titles = [...host.querySelectorAll(".ap-row .ap-title")].map((h) => h.textContent)
    expect(titles[0]).toBe("Job wait-1")
    expect(button("Approve")).toBeUndefined()
  })

  it("decides from the detail with one request, then re-reads Core's list", async () => {
    const api = fakeApi()
    await render(api)
    await openTitled("Job wait-1")
    await act(async () => button("Approve")!.click())
    await flush()
    expect(api.approveJob).toHaveBeenCalledExactlyOnceWith("wait-1")
    expect(api.jobs).toHaveBeenCalledTimes(2)
    expect(host.textContent).toContain("Approved: Job wait-1")
  })

  it("holds an unanswered decision: buttons off, and nothing is sent again", async () => {
    const api = fakeApi(async () => { throw new TypeError("Load failed") })
    await render(api)
    await openTitled("Job wait-1")
    await act(async () => button("Approve")!.click())
    await flush()
    expect(isUnconfirmed(jobScope, "wait-1")).toBe(true)
    // Held: the hold is shown and no decision is offered until the person checks.
    expect(button("Approve")).toBeUndefined()
    expect(button("Reject")).toBeUndefined()
    expect(button("I checked, let me decide again")).toBeDefined()
    expect(api.approveJob).toHaveBeenCalledTimes(1)
  })

  it("turns decisions off for a role without approve_writes", async () => {
    await render(fakeApi(undefined, ["view"]))
    await openTitled("Job wait-1")
    expect(host.textContent).toContain("Your role can't approve changes. An admin can.")
    expect(button("Approve")!.disabled).toBe(true)
  })

  it("offers Pause only on a running assignment and no decision there", async () => {
    await render(fakeApi())
    await openTitled("Job run-1")
    expect(button("Pause")).toBeDefined()
    expect(button("Approve")).toBeUndefined()
  })

  it("ignores a list that arrives after the workspace changed", async () => {
    let current = true
    const api = fakeApi()
    api.jobs.mockImplementation(async () => { current = false; return jobs })
    await render(api, { stillCurrent: () => current })
    expect(host.querySelectorAll(".ap-row").length).toBe(0)
  })
})
