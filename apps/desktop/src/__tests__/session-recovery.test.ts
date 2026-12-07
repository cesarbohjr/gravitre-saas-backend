import { describe, expect, it, vi } from "vitest"
import { ApiError, createApi, DesktopSessionChangedError, SignedOutError } from "../lib/api"
import { approvalFailure, approvalReceipt } from "../lib/receipt"
import { parseAuthDeepLink, type DesktopSession } from "../lib/session"

const base: DesktopSession = {
  accessToken: "old-access",
  refreshToken: "old-refresh",
  expiresAt: null,
  orgId: "org_a",
  environment: "production",
  apiBase: "https://api.gravitre.app",
  appBase: "https://gravitre.app",
}

function memoryStore(initial: DesktopSession | null) {
  let s = initial
  const sets: (DesktopSession | null)[] = []
  return {
    get: () => s,
    set: (next: DesktopSession | null) => {
      s = next
      sets.push(next)
    },
    sets,
  }
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })

describe("desktop session refresh", () => {
  it("keeps the new tokens when the same sign-in switched workspace during a refresh, and refuses the stale caller", async () => {
    const store = memoryStore({ ...base })
    let finishRefresh!: () => void
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.endsWith("/api/auth/companion-refresh")) {
          await new Promise<void>((r) => (finishRefresh = r))
          return json({ access_token: "new-access", refresh_token: "new-refresh", expires_at: 9999999999 })
        }
        return json({ detail: "expired" }, 401)
      }),
    )
    const pending = createApi(store).approvals()
    await vi.waitFor(() => expect(finishRefresh).toBeTypeOf("function"))
    store.set({ ...store.get()!, orgId: "org_b" })
    finishRefresh()
    await expect(pending).rejects.toBeInstanceOf(DesktopSessionChangedError)
    // The old refresh token is spent; losing the new one would sign the person out at the next refresh.
    expect(store.get()).toMatchObject({ orgId: "org_b", accessToken: "new-access", refreshToken: "new-refresh" })
    vi.unstubAllGlobals()
  })

  it("discards tokens from a refresh when a different sign-in replaced the session", async () => {
    const store = memoryStore({ ...base })
    let finishRefresh!: () => void
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.endsWith("/api/auth/companion-refresh")) {
          await new Promise<void>((r) => (finishRefresh = r))
          return json({ access_token: "new-access", refresh_token: "new-refresh" })
        }
        return json({}, 401)
      }),
    )
    const pending = createApi(store).approvals()
    await vi.waitFor(() => expect(finishRefresh).toBeTypeOf("function"))
    store.set({ ...base, accessToken: "other", refreshToken: "other-refresh", orgId: "org_c" })
    finishRefresh()
    await expect(pending).rejects.toBeInstanceOf(DesktopSessionChangedError)
    expect(store.get()).toMatchObject({ accessToken: "other", refreshToken: "other-refresh" })
    vi.unstubAllGlobals()
  })

  it("signs out, and does not loop, when the refresh token is rejected", async () => {
    const store = memoryStore({ ...base })
    const fetchMock = vi.fn(async (url: string) =>
      url.endsWith("/api/auth/companion-refresh") ? json({ detail: "Session expired. Sign in again." }, 401) : json({ detail: "expired" }, 401),
    )
    vi.stubGlobal("fetch", fetchMock)
    await expect(createApi(store).approvals()).rejects.toBeInstanceOf(SignedOutError)
    expect(store.get()).toBeNull()
    expect(fetchMock).toHaveBeenCalledTimes(2)
    vi.unstubAllGlobals()
  })

  it("stays signed in when the network is down during a refresh", async () => {
    const store = memoryStore({ ...base, expiresAt: Math.floor(Date.now() / 1000) - 10 })
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch") }))
    await expect(createApi(store).approvals()).rejects.toThrow("Failed to fetch")
    expect(store.get()).not.toBeNull()
    vi.unstubAllGlobals()
  })

  it("renews concurrent expired requests with a single refresh", async () => {
    const store = memoryStore({ ...base })
    let refreshes = 0
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith("/api/auth/companion-refresh")) {
          refreshes += 1
          return json({ access_token: "new-access", refresh_token: "new-refresh" })
        }
        return new Headers(init?.headers).get("authorization") === "Bearer new-access" ? json({ approvals: [] }) : json({}, 401)
      }),
    )
    const api = createApi(store)
    await Promise.all([api.approvals(), api.approvals(), api.approvals()])
    expect(refreshes).toBe(1)
    vi.unstubAllGlobals()
  })
})

describe("approval bound to the scope it was made in", () => {
  it("is not sent once the person has left that scope", async () => {
    const store = memoryStore({ ...base })
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => json({ success: true }))
    vi.stubGlobal("fetch", fetchMock)
    await expect(createApi(store).approve("apr_1", () => false)).rejects.toBeInstanceOf(DesktopSessionChangedError)
    expect(fetchMock).not.toHaveBeenCalled()
    vi.unstubAllGlobals()
  })
})

describe("approval receipts", () => {
  it("only says approved when Core did not report a failure or a pending state", () => {
    expect(approvalReceipt("Send invoice", { success: true })).toEqual({ tone: "ok", text: "Approved: Send invoice" })
    expect(approvalReceipt("Send invoice", { success: false, message: "Connector is offline" })).toEqual({ tone: "error", text: "Connector is offline" })
    expect(approvalReceipt("Send invoice", { status: "pending_approval" }).text).toMatch(/Another approver is still needed/)
    expect(approvalReceipt("Send invoice", { run: { status: "awaiting_admin_approval" } }).text).toMatch(/Another approver/)
  })

  it("shows a decision someone else made as a neutral notice, not a success or a failure of yours", () => {
    expect(approvalFailure(new ApiError("Approval already resolved", 409))).toEqual({
      tone: "ok",
      text: "Someone already decided this. Your decision was not applied.",
    })
    expect(approvalFailure(new ApiError("Couldn't approve (500)", 500))).toEqual({ tone: "error", text: "Couldn't approve (500)" })
  })
})

describe("gravitre://auth deep links", () => {
  it("rejects hosts outside Gravitre's and falls back to production", () => {
    const link = parseAuthDeepLink(
      "gravitre://auth?access_token=t&org_id=o&code=abc%20def&api_base=https://evil.example.com&app_base=http://gravitre.app",
    )
    expect(link?.code).toBe("ABCDEF")
    expect(link?.session.apiBase).toBe("https://gravitre-saas-backend-production.up.railway.app")
    expect(link?.session.appBase).toBe("https://gravitre.app")
  })

  it("ignores links that are not sign-in links or lack a token", () => {
    expect(parseAuthDeepLink("gravitre://open?view=appr")).toBeNull()
    expect(parseAuthDeepLink("gravitre://auth?org_id=o")).toBeNull()
    expect(parseAuthDeepLink("https://gravitre.app/auth?access_token=t&org_id=o")).toBeNull()
  })
})
