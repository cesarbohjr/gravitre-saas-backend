// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot } from "react-dom/client"

function renderHook(hook: () => unknown) {
  function Probe() {
    hook()
    return null
  }
  const root = createRoot(document.createElement("div"))
  act(() => root.render(<Probe />))
  act(() => root.unmount())
}

const swrCalls: Array<{ key: unknown; fetch: (key: never) => unknown }> = []
vi.mock("swr", () => ({
  default: (key: unknown, fetch: (key: never) => unknown) => {
    swrCalls.push({ key, fetch })
    return { data: undefined, error: undefined, mutate: vi.fn() }
  },
}))

const workspace = vi.hoisted(() => ({
  identity: { userId: "u1", workspace: '["org-1","production"]', key: '["u1","[\\"org-1\\",\\"production\\"]"]' } as
    | { userId: string; workspace: string; key: string }
    | null,
  scope: { orgId: "org-1", environment: "production", isCurrent: () => true } as Record<string, unknown> | undefined,
}))
vi.mock("@/lib/use-approval-workspace", () => ({
  useApprovalWorkspace: () => ({ identity: workspace.identity, loading: false, signedIn: true }),
  useActiveWorkspaceScope: () => ({ isCurrent: () => true, scope: workspace.scope }),
}))

const api = vi.hoisted(() => ({
  fetcher: vi.fn(async () => ({})),
  apiFetch: vi.fn(),
  playsList: vi.fn(async () => ({ plays: [] })),
}))
vi.mock("@/lib/fetcher", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/fetcher")>()),
  fetcher: api.fetcher,
  apiFetch: api.apiFetch,
  apiFetcher: api.fetcher,
}))
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>()
  return { ...actual, playsApi: { ...actual.playsApi, list: api.playsList } }
})

import { EvidenceRecommendationSheet, useEvidenceRecommendations } from "@/components/intelligence/evidence-play-recommendations"
import { usePlays } from "@/components/connectors/redesign/connector-usage"

beforeEach(() => {
  swrCalls.length = 0
  vi.clearAllMocks()
  workspace.identity = { userId: "u1", workspace: '["org-1","production"]', key: "id-org-1" }
  workspace.scope = { orgId: "org-1", environment: "production", isCurrent: () => true }
})

describe("workspace-scoped reads", () => {
  it("keys evidence recommendations and the play catalog by workspace and reads them with its scope", async () => {
    renderHook(() => useEvidenceRecommendations(true))
    const keys = swrCalls.map((call) => call.key)
    expect(keys).toContainEqual(["intelligence/evidence-recommendations", "id-org-1"])
    expect(keys).toContainEqual(["intelligence/evidence-play-catalog", "id-org-1"])
    const catalog = swrCalls.find((call) => JSON.stringify(call.key).includes("evidence-play-catalog"))
    await catalog?.fetch(catalog.key as never)
    expect(api.playsList).toHaveBeenCalledWith(workspace.scope)
    const recs = swrCalls.find((call) => JSON.stringify(call.key).includes("evidence-recommendations"))
    await recs?.fetch(recs.key as never)
    expect(api.fetcher).toHaveBeenCalledWith(
      expect.stringContaining("/evidence-recommendations"),
      expect.objectContaining({ workspaceScope: workspace.scope }),
    )
  })

  it("reads nothing before a workspace is known", () => {
    workspace.identity = null
    workspace.scope = undefined
    renderHook(() => useEvidenceRecommendations(true))
    renderHook(() => usePlays(true))
    expect(swrCalls.every((call) => call.key === null)).toBe(true)
  })

  it("shares the Plays page cache entry for connector usage and reads it scoped", async () => {
    renderHook(() => usePlays(true))
    const call = swrCalls.find((entry) => entry.key !== null)
    expect(call?.key).toEqual(["/api/plays", "id-org-1"])
    await call?.fetch(call.key as never)
    expect(api.fetcher).toHaveBeenCalledWith("/api/plays", expect.objectContaining({ workspaceScope: workspace.scope }))
  })
})

describe("workspace-bound writes", () => {
  const recommendation = {
    id: "rec-1", title: "Renewals at risk", description: "Three accounts", kind: "risk", sources: [],
    recommended_play_key: "customer-rescue", advisory_only: true, approval_required: true,
    business_impact: null, outcome_verified: false,
  }
  const plays = [{
    play: { key: "customer-rescue", name: "Customer rescue" },
    installation: { id: "inst-1", operatingMode: "ACT WITH APPROVAL" },
    readiness: { act_with_approval_ready: true },
  }] as never

  async function clickRequest() {
    const host = document.createElement("div")
    document.body.appendChild(host)
    const root = createRoot(host)
    await act(async () => root.render(
      <EvidenceRecommendationSheet recommendation={recommendation} plays={plays} onOpenChange={() => {}} onChanged={() => {}} />,
    ))
    const button = [...document.querySelectorAll("button")].find((b) => b.textContent === "Request approval-governed Play")
    await act(async () => button?.click())
    const text = document.body.textContent ?? ""
    await act(async () => root.unmount())
    host.remove()
    return { found: Boolean(button), text }
  }

  it("refuses to start a play once the workspace has changed, sending nothing", async () => {
    workspace.scope = { orgId: "org-1", environment: "production", isCurrent: () => false }
    const { found, text } = await clickRequest()
    expect(found).toBe(true)
    expect(api.apiFetch).not.toHaveBeenCalled()
    expect(text).toContain("Nothing was sent, because your workspace or environment changed.")
  })

  it("holds the request after an uncertain failure instead of claiming nothing happened", async () => {
    api.apiFetch.mockRejectedValueOnce(new TypeError("Failed to fetch"))
    const host = document.createElement("div")
    document.body.appendChild(host)
    const root = createRoot(host)
    await act(async () => root.render(
      <EvidenceRecommendationSheet recommendation={recommendation} plays={plays} onOpenChange={() => {}} onChanged={() => {}} />,
    ))
    const request = () => [...document.querySelectorAll("button")].find((b) => b.textContent === "Request approval-governed Play")
    await act(async () => request()?.click())
    const text = document.body.textContent ?? ""
    expect(text).toContain("We couldn't confirm whether the play started. Don't send it again")
    expect(text).not.toMatch(/not started|nothing was changed/i)
    expect(request()?.disabled).toBe(true)
    await act(async () => request()?.click())
    expect(api.apiFetch).toHaveBeenCalledTimes(1)
    await act(async () => root.unmount())
    host.remove()
  })

  it("starts the play with the workspace it was opened in", async () => {
    api.apiFetch.mockResolvedValueOnce(new Response(JSON.stringify({ recommendationId: "rec-1", playKey: "customer-rescue",
      playRun: {}, verifiedBusinessOutcome: false }), { status: 200 }))
    await clickRequest()
    expect(api.apiFetch).toHaveBeenCalledTimes(1)
    expect(api.apiFetch.mock.calls[0][1]).toEqual(expect.objectContaining({ workspaceScope: workspace.scope }))
  })
})
