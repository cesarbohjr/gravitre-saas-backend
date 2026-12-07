import { describe, expect, it, vi } from "vitest"
import { ApiError, createApi, SignedOutError } from "../lib/api"
import { APPROVAL_UNCONFIRMED, approvalFailure, approvalReceipt, CANT_REACH, errorText } from "../lib/receipt"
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
  it("keeps a workspace switch made while a refresh was in flight", async () => {
    const store = memoryStore({ ...base })
    let finishRefresh!: () => void
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/api/auth/companion-refresh")) {
        await new Promise<void>((r) => (finishRefresh = r))
        return json({ access_token: "new-access", refresh_token: "new-refresh", expires_at: 9999999999 })
      }
      const auth = new Headers(init?.headers).get("authorization")
      return auth === "Bearer new-access" ? json({ approvals: [] }) : json({ detail: "expired" }, 401)
    })
    vi.stubGlobal("fetch", fetchMock)
    const api = createApi(store)
    const pending = api.approvals()
    await vi.waitFor(() => expect(finishRefresh).toBeTypeOf("function"))
    // The person switches workspace while the token is being renewed.
    store.set({ ...store.get()!, orgId: "org_b" })
    finishRefresh()
    await pending
    expect(store.get()).toMatchObject({ orgId: "org_b", accessToken: "new-access", refreshToken: "new-refresh" })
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

describe("intentional 403 from Core", () => {
  it("is a refusal, not an expired session: no refresh, no sign-out, Core's reason kept", async () => {
    const store = memoryStore({ ...base })
    const denied = "Your role doesn't allow this (approve actions). Ask an admin to change it in Trust & Safety > Role permissions."
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => json({ detail: denied }, 403))
    vi.stubGlobal("fetch", fetchMock)
    const err = await createApi(store).approve("apr_1").catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).not.toBeInstanceOf(SignedOutError)
    expect(err.status).toBe(403)
    expect(err.message).toBe(denied)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(store.get()).not.toBeNull()
    expect(approvalFailure(err)).toEqual({ tone: "error", text: denied })
    vi.unstubAllGlobals()
  })
})

describe("approval pinned to its workspace", () => {
  it("sends the workspace the decision was made in, not the current one", async () => {
    const store = memoryStore({ ...base, orgId: "org_b" })
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => json({ success: true }))
    vi.stubGlobal("fetch", fetchMock)
    await createApi(store).approve("apr_1", "org_a")
    const init = fetchMock.mock.calls[0][1] as RequestInit
    expect(new Headers(init.headers).get("x-org-id")).toBe("org_a")
    expect(init.method).toBe("POST")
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
    expect(approvalFailure(new ApiError("Role does not allow approve_writes", 403))).toEqual({
      tone: "error",
      text: "Role does not allow approve_writes",
    })
  })

  it("never calls a decision failed or done when no answer came back", () => {
    // The request may have reached Core and been applied: a dropped connection, a timeout, a server error.
    for (const err of [new TypeError("Failed to fetch"), new TypeError("Load failed"), new ApiError("Couldn't approve (500)", 500), new ApiError("Gateway timeout", 504), new ApiError("Timeout", 408)]) {
      expect(approvalFailure(err)).toEqual({ tone: "error", text: APPROVAL_UNCONFIRMED })
      expect(approvalFailure(err, "That rejection didn't go through").text).toBe(APPROVAL_UNCONFIRMED)
    }
    expect(APPROVAL_UNCONFIRMED).toMatch(/Check Approvals before deciding again/)
    // A clear refusal is not "unknown": Core's reason is kept, and the caller's fallback names the action.
    expect(approvalFailure(new ApiError("", 400), "That rejection didn't go through").text).toBe("That rejection didn't go through")
  })
})

describe("load errors", () => {
  it("say the connection is down in plain words, not the engine's 'Failed to fetch'", () => {
    expect(errorText(new TypeError("Failed to fetch"), "Couldn't load approvals")).toBe(CANT_REACH)
    expect(errorText(new TypeError("NetworkError when attempting to fetch resource."), "x")).toBe(CANT_REACH)
    expect(errorText(new ApiError("Not a member of this organization", 403), "x")).toBe("Not a member of this organization")
    expect(errorText(null, "Couldn't load approvals")).toBe("Couldn't load approvals")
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
