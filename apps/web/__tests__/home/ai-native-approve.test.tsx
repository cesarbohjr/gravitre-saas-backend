// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({
  approve: vi.fn(),
  approveAssignment: vi.fn(),
  current: true,
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}))
const scope = vi.hoisted(() => ({ orgId: "org-a", environment: "production", isCurrent: () => mocks.current }))

vi.mock("@/components/agents/overlays/toast", () => ({ toast: mocks.toast }))
vi.mock("@/components/gravitre/ai-workspace-provider", () => ({
  useGravitreAIWorkspace: () => ({ summonWorkspace: vi.fn(), pageContext: {} }),
}))
vi.mock("@/lib/api", () => ({ approvalsApi: { approve: mocks.approve } }))
vi.mock("@/lib/demo-assignments", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/demo-assignments")>()),
  approveAssignment: mocks.approveAssignment,
}))
vi.mock("@/lib/use-approval-workspace", () => ({
  useApprovalWorkspace: () => ({ identity: { userId: "u1", workspace: '["org-a","production"]', key: "k" }, loading: false, signedIn: true }),
  useActiveWorkspaceScope: () => ({ scope, isCurrent: scope.isCurrent }),
}))
vi.mock("next/link", () => ({ default: ({ children, href, ...rest }: { children: React.ReactNode; href: string }) => <a href={href} {...rest}>{children}</a> }))

import { AiNativeView, type AiNativeData } from "@/components/home/v3/ai-native-view"
import { Megaphone } from "lucide-react"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/**
 * The quick Approve on Home is a real decision. It is sent pinned to the workspace it was made in,
 * reports only what Core answered, and follows the unconfirmed-decision rule: no answer from Core
 * is said in place, nothing is retried and no second Approve is offered.
 */
const coreError = (status: number, message: string) => Object.assign(new Error(message), { name: "ApiRequestError", status })

function data(over: Partial<AiNativeData> = {}): AiNativeData {
  return {
    agents: [], agentsLoaded: true, agentsFailed: false, decisionsLoaded: true,
    approvals: [{ id: "p1", title: "Create HubSpot contact", viewerCanApprove: true }],
    assignments: [],
    runsThisWeek: 3, activeConnectors: 2, approvalPolicies: 1, hasCustomReports: false,
    ...over,
  }
}

let root: Root
let container: HTMLDivElement
const onDecided = vi.fn()

beforeEach(() => {
  vi.clearAllMocks()
  mocks.current = true
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
})
afterEach(() => {
  act(() => root.unmount())
  container.remove()
})

const render = (d = data()) => act(() => root.render(<AiNativeView data={d} userName="Dana" onOpenReports={() => {}} onDecided={onDecided} />))
const approveButton = () => [...container.querySelectorAll<HTMLButtonElement>("[data-dashboard-decisions] button")].find((b) => /^Approv/.test(b.textContent ?? ""))
const notice = () => [...container.querySelectorAll('[role="status"]')].find((n) => n.textContent?.includes("didn't get an answer"))

describe("Home quick Approve", () => {
  it.each([[false, false], [null, false], [undefined, false], [true, true]] as const)(
    "is offered only when Core says this person may approve (%s, plan changed %s)", (viewerCanApprove, planChanged) => {
      render(data({ approvals: [{ id: "p1", title: "Create HubSpot contact", viewerCanApprove, planChanged }] }))
      expect(approveButton()).toBeUndefined()
      const link = [...container.querySelectorAll("[data-dashboard-decisions] a")].find((a) => a.textContent === "Review")
      expect(link?.getAttribute("href")).toBe("/approvals?id=p1")
      expect(container.textContent).not.toMatch(/needs? you/)
    },
  )

  it("shows a person, never their account id, a model id or the stored reason", () => {
    render(data({
      approvals: [{ id: "p1", title: "SLA Rescue", description: "Workflow execution approval", action: "Execute workflow", requestedByName: "m2-requester-a4d2a45f-1c2d-4e5f-8a9b-0c1d2e3f4a5b" }],
      agents: [{ id: "a1", name: "Triage agent", role: "Support", department: "Support", status: "idle", model: "gpt-4.1", lastAction: "No recent activity" }] as unknown as AiNativeData["agents"],
    }))
    expect(container.textContent).toContain("Asked by A teammate")
    expect(container.textContent).not.toMatch(/m2-requester|gpt-4\.1|execution approval|Execute workflow|No recent activity/)
  })

  it("is sent pinned to the workspace and reports Core's answer, not a fixed success", async () => {
    mocks.approve.mockResolvedValue({ approval_status: "revoked", status: "cancelled" })
    render()
    await act(async () => approveButton()!.click())
    expect(mocks.approve).toHaveBeenCalledWith("p1", undefined, scope)
    expect(mocks.toast.warning).toHaveBeenCalledWith("Approval revoked", expect.anything())
    expect(mocks.toast.success).not.toHaveBeenCalled()
  })

  it("keeps the card when Core says the request still needs approval", async () => {
    mocks.approve.mockResolvedValue({ status: "pending_approval" })
    render()
    await act(async () => approveButton()!.click())
    expect(mocks.toast.info).toHaveBeenCalledWith("Decision recorded", expect.anything())
    expect(container.textContent).toContain("Create HubSpot contact")
  })

  it("no answer from Core: said in place with focus, no second Approve, no retry, no error toast", async () => {
    mocks.approve.mockRejectedValue(coreError(504, "Upstream timed out"))
    render()
    await act(async () => approveButton()!.click())
    const status = notice()
    expect(status?.textContent).toContain("may or may not have gone through")
    expect(document.activeElement).toBe(status)
    expect(approveButton()!.disabled).toBe(true)
    await act(async () => approveButton()!.click())
    expect(mocks.approve).toHaveBeenCalledTimes(1)
    expect(mocks.toast.error).not.toHaveBeenCalled()
    expect(mocks.toast.success).not.toHaveBeenCalled()
    expect(onDecided).not.toHaveBeenCalled()
  })

  it("control: a refusal stays a refusal, with Core's reason and no invitation to retry", async () => {
    mocks.approve.mockRejectedValue(coreError(403, "You can't approve this request"))
    render()
    await act(async () => approveButton()!.click())
    expect(mocks.toast.error).toHaveBeenCalledWith("You can't approve this request")
    expect(notice()).toBeUndefined()
    expect(approveButton()!.disabled).toBe(false)
  })

  it("an answer that arrives after a workspace switch is not shown in the new workspace", async () => {
    let resolve!: (v: unknown) => void
    mocks.approve.mockReturnValue(new Promise((r) => { resolve = r }))
    render()
    await act(async () => approveButton()!.click())
    mocks.current = false
    await act(async () => resolve({ status: "approved", approval_status: "approved" }))
    expect(mocks.toast.info).not.toHaveBeenCalled()
    expect(mocks.toast.success).not.toHaveBeenCalled()
    expect(onDecided).not.toHaveBeenCalled()
  })

  it("an assignment approval is pinned too and reports the job state Core returned", async () => {
    mocks.approveAssignment.mockResolvedValue({ jobId: "job-1", status: "running" })
    render(data({
      approvals: [],
      assignments: [{
        id: "job-1", viewerCanApprove: true, title: "Send renewal reminders", brief: "", status: "needs_approval", progress: 50, steps: [],
        agent: { name: "Deal desk agent", role: "", gradient: "", icon: Megaphone },
      } as unknown as NonNullable<AiNativeData["assignments"]>[number]],
    }))
    await act(async () => approveButton()!.click())
    expect(mocks.approveAssignment).toHaveBeenCalledWith("job-1", undefined, scope)
    expect(mocks.toast.info).toHaveBeenCalledWith("Approval recorded", expect.anything())
    expect(mocks.toast.success).not.toHaveBeenCalled()
  })
})
