// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ActivityEvent, AgentJob } from "@companion/api"
import { jobScopeKey } from "@companion/recovery"
import { toAssignment } from "@companion/model"
import { Assignments, assignmentLine, progressOf } from "../screens/Assignments"
import { Activity, toneOf } from "../screens/Activity"
import { allowApprove } from "./helpers/lock"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const jobScope = jobScopeKey("org-1", "production")
const job = (id: string, status: string, extra: Record<string, unknown> = {}): AgentJob => ({
  jobId: id, kind: "agent_run", status, result: { action_title: `Job ${id}`, ...extra }, error: null, createdAt: "2026-12-09T10:00:00Z", finishedAt: null,
})
const calls = (...ok: boolean[]) => ok.map((s, i) => ({ action: i % 2 ? "gmail.draft" : "hubspot.search", result: { success: s } }))
let root: Root
let host: HTMLDivElement
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
const button = (label: string) => [...host.querySelectorAll("button")].find((b) => b.textContent === label || b.getAttribute("aria-label") === label) as HTMLButtonElement | undefined
const headings = () => [...host.querySelectorAll("h2.sec-h")].map((h) => h.textContent)

beforeEach(() => { localStorage.clear(); host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
afterEach(() => { act(() => root.unmount()); host.remove() })

function api(jobs: AgentJob[]) {
  return {
    jobs: vi.fn(async () => jobs),
    approveJob: vi.fn(async () => {}),
    rejectJob: vi.fn(async (_id: string, _r: string) => {}),
    pauseJob: vi.fn(async () => {}),
    capabilities: vi.fn(async () => ({ role: "admin", capabilities: ["approve_writes"] })),
  }
}

describe("phone Assignments, native design", () => {
  it("progress comes only from Core: steps done out of the plan, or the reported percentage, else nothing", () => {
    expect(progressOf(toAssignment(job("a", "running", { tool_calls: calls(true, true, false, false) })))).toEqual({ value: 0.4, label: "Step 3 of 5" })
    expect(progressOf(toAssignment(job("b", "running", { progress_percent: 40 })))).toEqual({ value: 0.4, label: "40%" })
    expect(progressOf(toAssignment(job("c", "running")))).toBeNull()
    expect(progressOf(toAssignment(job("d", "completed", { progress_percent: 100 })))).toBeNull()
  })

  it("the row's second line is the approval prompt, the outcome, or the objective, never invented", () => {
    const a = toAssignment(job("a", "running", { task: { description: "Summarize Q4 renewals" } }))
    expect(assignmentLine(a)).toBe(a.objective === a.title ? null : a.objective)
    expect(assignmentLine({ ...a, status: "waiting", approvalPrompt: "1 approval waiting" })).toBe("1 approval waiting")
    expect(assignmentLine({ ...a, status: "failed", outcome: "Sheets access expired" })).toBe("Sheets access expired")
  })

  it("lists work that ended without a confirmed result under Needs attention", async () => {
    const a = api([job("p", "completed", { outcome: { status: "partial_success" } })])
    await act(async () => root.render(<Assignments api={a} jobScope={jobScope} stillCurrent={() => true} confirmApprove={allowApprove} initiallyOnline />))
    await flush()
    expect(headings()).toEqual(["Needs attention"])
    expect(host.textContent).toContain("Job p")
  })

  it("groups active work by what it needs, and keeps done work behind the Done filter", async () => {
    const a = api([job("d", "completed"), job("w", "completed", { requires_approval: true }), job("r", "running"), job("f", "failed")])
    await act(async () => root.render(<Assignments api={a} jobScope={jobScope} stillCurrent={() => true} confirmApprove={allowApprove} initiallyOnline />))
    await flush()
    expect(headings()).toEqual(["Needs approval", "Running", "Needs attention"])
    expect(button("Active 3")!.getAttribute("aria-pressed")).toBe("true")
    await act(async () => button("Done 1")!.click())
    expect(headings()).toEqual(["Done"])
  })

  it("the detail is a pushed page; Reject opens the sheet and sends the reason once", async () => {
    const a = api([job("w", "completed", { requires_approval: true, tool_calls: calls(true) })])
    await act(async () => root.render(<Assignments api={a} jobScope={jobScope} stillCurrent={() => true} confirmApprove={allowApprove} initiallyOnline />))
    await flush()
    await act(async () => (host.querySelector(".ap-row") as HTMLButtonElement).click())
    expect(host.querySelector(".detail-page")).not.toBeNull()
    expect(document.activeElement?.id).toBe("assignment-heading")
    expect(host.textContent).toContain("1 of 2 done")
    await act(async () => button("Reject")!.click())
    const box = document.getElementById("assignment-reason") as HTMLTextAreaElement
    expect(document.activeElement).toBe(box)
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(box, "  Wrong owner ")
      box.dispatchEvent(new Event("input", { bubbles: true }))
    })
    const sheetReject = host.querySelector('[role="dialog"] .btn.danger') as HTMLButtonElement
    await act(async () => sheetReject.click())
    await flush()
    expect(a.rejectJob).toHaveBeenCalledExactlyOnceWith("w", "Wrong owner")
    expect(host.querySelector('[role="dialog"]')).toBeNull()
    expect(host.textContent).toContain("Rejected: Job w")
  })

  it("offline: Approve and Reject are disabled and nothing is sent", async () => {
    const a = api([job("w", "completed", { requires_approval: true })])
    await act(async () => root.render(<Assignments api={a} jobScope={jobScope} stillCurrent={() => true} confirmApprove={allowApprove} initiallyOnline={false} />))
    await flush()
    await act(async () => (host.querySelector(".ap-row") as HTMLButtonElement).click())
    expect(button("Approve")!.disabled).toBe(true)
    expect(button("Reject")!.disabled).toBe(true)
    expect(a.approveJob).not.toHaveBeenCalled()
  })
})

describe("phone Activity, native design", () => {
  const ev = (id: string, created_at: string, status: string): ActivityEvent => ({ id, title: `Event ${id}`, created_at, status, event_type: "x", source: "agent", body: null, url: null, metadata: { agent_name: "Ava" } } as unknown as ActivityEvent)

  it("groups by day under a heading, with the time, who and Core's status in each row", async () => {
    const api = { activity: vi.fn(async () => [ev("a", "2026-12-10T10:48:00Z", "pending"), ev("b", "2026-12-10T10:42:00Z", "completed"), ev("c", "2026-12-08T17:20:00Z", "failed")]) }
    await act(async () => root.render(<Activity api={api} appBase="https://gravitre.app" orgId="o" environment="production" stillCurrent={() => true} openUrl={() => {}} initiallyOnline />))
    await flush()
    expect(headings().length).toBe(2)
    const rows = [...host.querySelectorAll(".act-row")]
    expect(rows).toHaveLength(3)
    expect(rows[0].textContent).toContain("Waiting")
    expect(rows[0].querySelector(".pill")!.className).toContain("risk-medium")
    expect(rows[2].querySelector(".pill")!.className).toContain("risk-high")
  })

  it("maps desktop's status words to the design's colours", () => {
    expect(toneOf("Done")).toBe("risk-low")
    expect(toneOf("Failed")).toBe("risk-high")
    expect(toneOf("Running")).toBe("tone-run")
    expect(toneOf("Something else")).toBe("")
  })
})
