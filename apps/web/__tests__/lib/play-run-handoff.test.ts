import { beforeEach, describe, expect, it, vi } from "vitest"

const { transport } = vi.hoisted(() => ({ transport: vi.fn() }))
vi.mock("@/lib/fetcher", () => ({ apiFetch: transport }))
import { PlayRequestRejected, parsePlayRunHandoff, readScopedPlayInstallation, savePlaySetup, startPlayWithApproval } from "@/lib/play-run-handoff"

const org = "c069bb52-7d1c-4e14-ab34-2f1e01c54df2"
const run = "a191ee5a-8324-44ca-9de9-fd26435cf0fd"
const playRun = "869790ef-e280-4e97-9463-1318d7c88254"
const install = "12eb0427-af18-4bde-8c20-8af3eb02d3cf"
const scope = { orgId: org, environment: "sandbox", isCurrent: () => true }
const play = "revenue-recovery"
const setupResponse = {
  installation: { id: install, orgId: org, environmentName: "sandbox", playKey: play, goalId: null,
    operatingMode: "ACT WITH APPROVAL", status: "ready" },
}
const awaiting = {
  status: "awaiting_approval", executionAuthority: "canonical_workflow_runtime",
  operatingMode: "ACT WITH APPROVAL", playRunId: playRun,
  workflowRuns: [{ runId: run, status: "pending_approval", approvalRequired: true }],
}

describe("Play setup and governed handoff", () => {
  beforeEach(() => transport.mockReset())

  it("saves the current installation then starts it through the existing governed API", async () => {
    transport.mockResolvedValueOnce(Response.json(setupResponse)).mockResolvedValueOnce(Response.json(awaiting))
    const saved = await savePlaySetup(play, { playVersion: "1", operatingMode: "ACT WITH APPROVAL", goalId: null }, scope)
    const id = saved.installation?.id
    expect(id).toBe(install)
    expect(await startPlayWithApproval(play, id!, scope)).toEqual({
      id: playRun, status: "awaiting_approval", approvals: [{ id: run, href: `/runs/${run}` }],
    })
    expect(transport.mock.calls.map(([url, init]) => [url, init.method, init.workspaceScope, JSON.parse(init.body)])).toEqual([
      [`/api/plays/${play}/installation`, "PUT", scope, { playVersion: "1", operatingMode: "ACT WITH APPROVAL", goalId: null, status: "ready" }],
      [`/api/plays/${play}/runs`, "POST", scope, { installationId: install }],
    ])
  })

  it("rejects installation responses from another tenant, environment or Play", () => {
    for (const change of [{ orgId: "foreign" }, { environmentName: "production" }, { playKey: "other" }]) {
      expect(() => readScopedPlayInstallation({ installation: { ...setupResponse.installation, ...change } }, play, scope)).toThrow("does not match")
    }
    expect(readScopedPlayInstallation({ installation: null }, play, scope)).toEqual({ installation: null })
  })

  it("cannot invent a run, approval status, href or successful result from an inconsistent receipt", () => {
    expect(parsePlayRunHandoff({ ...awaiting, playRunId: "" })).toBeNull()
    expect(parsePlayRunHandoff({ ...awaiting, executionAuthority: "unknown" })).toBeNull()
    expect(parsePlayRunHandoff({ ...awaiting, workflowRuns: [{ runId: "//outside.invalid", approvalRequired: true, status: "pending_approval" }] })).toBeNull()
    expect(parsePlayRunHandoff({ ...awaiting, workflowRuns: [{ runId: run, approvalRequired: false, status: "pending_approval" }] })).toBeNull()
    expect(parsePlayRunHandoff({ ...awaiting, workflowRuns: [{ runId: run, approvalRequired: true, status: "completed" }] })).toBeNull()
    expect(parsePlayRunHandoff({ ...awaiting, status: "running" })).toBeNull()
    expect(parsePlayRunHandoff({ ...awaiting, status: "completed" })).toBeNull()
    expect(parsePlayRunHandoff({ ...awaiting, status: "running", workflowRuns: [] })).toBeNull()
    expect(parsePlayRunHandoff({ ...awaiting, workflowRuns: [...awaiting.workflowRuns, { runId: "bad" }] })).toBeNull()
  })

  it("distinguishes a rejected start from a response that cannot confirm what Core committed", async () => {
    transport.mockResolvedValueOnce(Response.json({ detail: "No approved installation" }, { status: 403 }))
    await expect(startPlayWithApproval(play, install, scope)).rejects.toBeInstanceOf(PlayRequestRejected)
    transport.mockResolvedValueOnce(Response.json({}, { status: 503 }))
    await expect(startPlayWithApproval(play, install, scope)).rejects.not.toBeInstanceOf(PlayRequestRejected)
  })

  it("retains one link per real pending workflow, ignoring non-approval workflows", () => {
    const mixed = { ...awaiting, workflowRuns: [...awaiting.workflowRuns, ...awaiting.workflowRuns, { runId: playRun, approvalRequired: false, status: "running" }] }
    expect(parsePlayRunHandoff(mixed)?.approvals).toEqual([{ id: run, href: `/runs/${run}` }])
  })
})
