import { beforeEach, describe, expect, it, vi } from "vitest"

const { apiFetch } = vi.hoisted(() => ({ apiFetch: vi.fn() }))
vi.mock("@/lib/fetcher", () => ({ apiFetch, fetcher: vi.fn() }))

import { approvalsApi, runsApi, workflowsApi } from "@/lib/api"
import { approvalDecisionReceipt } from "@/components/approvals/decision-queue/decision-receipt"

describe("run detail approval binding", () => {
  beforeEach(() => apiFetch.mockReset())

  it.each([
    ["/api/approvals/run-a/approve", (scope: Scope) => approvalsApi.approve("run-a", undefined, scope), {}],
    ["/api/approvals/run-a/reject", (scope: Scope) => approvalsApi.reject("run-a", undefined, scope), {}],
    ["/api/workflows/runs/run-a/resume", (scope: Scope) => workflowsApi.resumeRun("run-a", { decision: "rejected" }, scope), { decision: "rejected" }],
    ["/api/workflows/runs/run-a/approval-batch/decide", (scope: Scope) => workflowsApi.decideApprovalBatch("run-a", batch, scope), batch],
  ] as const)("passes the captured scope and existing POST body through %s", async (url, call, body) => {
    const scope = { orgId: "org-a", environment: "staging", isCurrent: () => true }
    apiFetch.mockResolvedValue(Response.json({ status: "completed" }))
    const receipt = await call(scope)
    expect(apiFetch).toHaveBeenCalledExactlyOnceWith(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      workspaceScope: scope,
    })
    expect(approvalDecisionReceipt(receipt)).toMatchObject({ tone: "info", title: "Run finished" })
  })

  it.each([
    ["/api/runs/run-a/retry", (scope: Scope) => runsApi.retry("run-a", scope)],
    ["/api/runs/run-a/steps/step-a/retry", (scope: Scope) => runsApi.retryStep("run-a", "step-a", scope)],
    ["/api/runs/run-a/resume-paused", (scope: Scope) => runsApi.resumePaused("run-a", scope)],
    ["/api/runs/run-a/rollback", (scope: Scope) => runsApi.rollback("run-a", scope)],
    ["/api/runs/run-a/compensate", (scope: Scope) => runsApi.compensate("run-a", scope)],
  ] as const)("pins recovery dispatch to the captured workspace at %s", async (url, call) => {
    const scope = { orgId: "org-a", environment: "staging", isCurrent: () => true }
    apiFetch.mockResolvedValue(Response.json({ success: true }))
    await call(scope)
    expect(apiFetch).toHaveBeenCalledExactlyOnceWith(url, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}", workspaceScope: scope,
    })
  })

  it.each(["pause", "cancel"] as const)("pins the canonical %s interrupt to the captured workspace", async (signal) => {
    const scope = { orgId: "org-a", environment: "staging", isCurrent: () => true }
    apiFetch.mockResolvedValue(Response.json({ interrupt: { appliedEagerly: false } }))
    await runsApi[signal]("run-a", scope)
    expect(apiFetch).toHaveBeenCalledExactlyOnceWith("/api/agent-interrupts", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ targetType: "workflow_run", targetId: "run-a", signal }), workspaceScope: scope,
    })
  })
})

type Scope = { orgId: string; environment: string; isCurrent: () => boolean }
const batch = { batchId: "batch-a", decisions: [{ itemKey: "item-a", decision: "approved" as const }], resume: true }
