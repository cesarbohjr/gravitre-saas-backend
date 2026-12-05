import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const f = vi.hoisted(() => ({
  selection: { orgId: "workspace-a", environment: "staging" },
  token: vi.fn<() => Promise<string | null>>(),
  recovery: vi.fn<() => Promise<string | null>>(),
}))
vi.mock("@/lib/org-context", () => ({
  getSelectedOrgFromStorage: () => ({ id: f.selection.orgId }),
  recoverSelectedOrgAfterMembershipDenied: f.recovery,
}))
vi.mock("@/lib/environment-context", () => ({
  getEnvironmentHeader: () => f.selection.environment,
  getSelectedEnvironmentFromStorage: () => f.selection.environment,
}))
vi.mock("@/lib/department-context", () => ({ getDepartmentHeader: () => null }))
vi.mock("@/lib/auth-context", () => ({ getAccessToken: f.token }))
vi.mock("@/lib/auth-transition", () => ({ clearAuthTransition: vi.fn() }))
vi.mock("@/lib/billing-plan-required", () => ({ emitPlanRequired: vi.fn() }))
vi.mock("@/lib/supabaseClient", () => ({ supabaseClient: { auth: {} } }))

import { apiFetch } from "@/lib/fetcher"
import { savePlaySetup, startPlayWithApproval } from "@/lib/play-run-handoff"
import { runsApi } from "@/lib/api"

describe("approval requests bound to the active workspace", () => {
  beforeEach(() => {
    f.selection.orgId = "workspace-a"
    f.selection.environment = "staging"
    f.token.mockReset().mockResolvedValue("fixture")
    f.recovery.mockReset()
    vi.stubGlobal("window", {
      location: { origin: "https://example.invalid" },
      sessionStorage: { removeItem: vi.fn() },
    })
  })

  afterEach(() => vi.unstubAllGlobals())

  it("does not dispatch after the workspace changes during session refresh", async () => {
    let complete: (token: string) => void = () => {}
    f.token.mockImplementation(() => new Promise((resolve) => { complete = resolve }))
    const send = vi.fn()
    vi.stubGlobal("fetch", send)
    const request = apiFetch("/api/approvals/synthetic/approve", {
      method: "POST",
      workspaceScope: { orgId: "workspace-a", environment: "staging" },
    })
    f.selection.orgId = "workspace-b"
    complete("fixture")
    await expect(request).rejects.toThrow("Your workspace or environment changed")
    expect(send).not.toHaveBeenCalled()
  })

  it.each([
    (scope: RecoveryScope) => runsApi.retry("synthetic", scope),
    (scope: RecoveryScope) => runsApi.pause("synthetic", scope),
  ])("does not dispatch recovery after a workspace switch while awaiting auth", async (call) => {
    let finish: (token: string) => void = () => {}
    f.token.mockImplementation(() => new Promise((resolve) => { finish = resolve }))
    const send = vi.fn()
    vi.stubGlobal("fetch", send)
    const request = call({ orgId: "workspace-a", environment: "staging" })
    f.selection.environment = "production"
    finish("fixture")
    await expect(request).rejects.toThrow("Your workspace or environment changed")
    expect(send).not.toHaveBeenCalled()
  })

  it.each([
    (scope: RecoveryScope) => savePlaySetup("revenue-recovery", { playVersion: "1", operatingMode: "OBSERVE", goalId: null }, scope),
    (scope: RecoveryScope) => startPlayWithApproval("revenue-recovery", "synthetic-install", scope),
  ])("never dispatches Play setup or start after its workspace changes during auth", async (call) => {
    let finish: (token: string) => void = () => {}
    f.token.mockImplementation(() => new Promise((resolve) => { finish = resolve }))
    const send = vi.fn()
    vi.stubGlobal("fetch", send)
    const request = call({ orgId: "workspace-a", environment: "staging" })
    f.selection.orgId = "workspace-b"
    finish("fixture")
    await expect(request).rejects.toThrow("Your workspace or environment changed")
    expect(send).not.toHaveBeenCalled()
  })

  it("keeps a scoped queue read in the pinned workspace and does not retry it elsewhere", async () => {
    const send = vi.fn().mockResolvedValue(Response.json({ detail: "Not a member of the requested organization" }, { status: 403 }))
    vi.stubGlobal("fetch", send)
    const result = await apiFetch("/api/approvals?status=history", {
      workspaceScope: { orgId: "workspace-a", environment: "staging" },
    })
    expect(result.status).toBe(403)
    expect(send).toHaveBeenCalledTimes(1)
    const [url, init] = send.mock.calls[0]
    expect(url).toBe("/api/approvals?status=history&org_id=workspace-a")
    expect(init.headers.get("x-org-id")).toBe("workspace-a")
    expect(init.headers.get("x-environment")).toBe("staging")
    expect(f.recovery).not.toHaveBeenCalled()
  })
})

type RecoveryScope = { orgId: string; environment: string }
