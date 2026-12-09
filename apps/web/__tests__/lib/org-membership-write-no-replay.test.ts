/** @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const ORG_STORAGE_KEY = "gravitre:selectedOrg"
const denied = () =>
  new Response(JSON.stringify({ detail: "Not a member of the requested organization" }), {
    status: 403,
    headers: { "content-type": "application/json" },
  })

describe("apiFetch membership recovery", () => {
  const calls: Array<{ url: string; method: string; org: string | null }> = []

  beforeEach(() => {
    vi.resetModules()
    calls.length = 0
    window.localStorage.clear()
    window.localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ id: "org-a", name: "Workspace A" }))
    vi.doMock("@/lib/auth-context", () => ({ getAccessToken: vi.fn().mockResolvedValue("token") }))
    vi.doMock("@/lib/supabaseClient", () => ({ supabaseClient: { auth: { getUser: vi.fn() } } }))
    vi.doMock("@/lib/org-context", async (importOriginal) => {
      const actual = await importOriginal<typeof import("@/lib/org-context")>()
      return {
        ...actual,
        recoverSelectedOrgAfterMembershipDenied: vi.fn(async () => {
          window.localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ id: "org-b", name: "Workspace B" }))
          return "org-b"
        }),
      }
    })
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        const org = new Headers(init.headers).get("x-org-id")
        calls.push({ url, method: String(init.method ?? "GET"), org })
        return org === "org-a" ? denied() : new Response("{}", { status: 200 })
      }),
    )
  })
  afterEach(() => vi.unstubAllGlobals())

  it("replays a read under the recovered workspace", async () => {
    const { apiFetch } = await import("@/lib/fetcher")
    const response = await apiFetch("/api/goals")
    expect(response.status).toBe(200)
    expect(calls.map((c) => c.org)).toEqual(["org-a", "org-b"])
  })

  it("never replays a write in a different workspace", async () => {
    const { apiFetch } = await import("@/lib/fetcher")
    const response = await apiFetch("/api/goals/objectives", { method: "POST", body: "{}" })
    expect(response.status).toBe(403)
    expect(calls).toHaveLength(1)
    expect(calls[0]).toMatchObject({ method: "POST", org: "org-a" })
    // A denied write changes nothing: no replay and no workspace switch. The next read
    // repairs the stale selection (see the test above).
    expect(JSON.parse(window.localStorage.getItem(ORG_STORAGE_KEY) ?? "{}").id).toBe("org-a")
  })
})
