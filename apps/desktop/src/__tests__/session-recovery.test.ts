import { describe, expect, it, vi } from "vitest"
import { ApiError, createApi, DesktopSessionChangedError, SignedOutError } from "../lib/api"
import { APPROVAL_UNCONFIRMED, approvalFailure, approvalReceipt, CANT_REACH, errorText } from "../lib/receipt"
import { type DesktopSession } from "../lib/session"
import { parseHandoffLink } from "../lib/handoff"
import { PRODUCTION_PROFILE } from "../lib/profile"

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

describe("intentional 403 from Core", () => {
  it("is a refusal, not an expired session: no refresh, no sign-out, Core's reason kept", async () => {
    const store = memoryStore({ ...base })
    const denied = "Your role doesn't allow this (approve actions). Ask an admin to change it in Trust & Safety > Role permissions."
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => json({ detail: denied }, 403))
    vi.stubGlobal("fetch", fetchMock)
    const err = await createApi(store).approve("apr_1", () => true).catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).not.toBeInstanceOf(SignedOutError)
    expect(err.status).toBe(403)
    expect(err.message).toBe(denied)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(store.get()).not.toBeNull()
    expect(approvalFailure(err)).toEqual({ tone: "error", text: denied })
    vi.unstubAllGlobals()
  })

  it("keeps Core's reason when it comes as an object (Objective reviewer refusal, cd81eee)", async () => {
    const store = memoryStore({ ...base })
    const message = "The person who requested this Objective run cannot also approve it."
    const fetchMock = vi.fn(async () =>
      json({ detail: { code: "objective_reviewer_ineligible", reason: "requester", message } }, 403),
    )
    vi.stubGlobal("fetch", fetchMock)
    const err = await createApi(store).approve("run_1", () => true).catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err.status).toBe(403)
    expect(err.message).toBe(message)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(approvalFailure(err)).toEqual({ tone: "error", text: message })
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

  it("shows Core's hold reason when an approval is recorded but the run stays pending (Core 6d0351a)", () => {
    const message = "The Objective changed after this run was opened; its approvals no longer apply."
    const receipt = approvalReceipt("Send invoice", {
      status: "pending_approval", message: "Approval recorded", reason: { code: "objective_revision_changed", message },
    })
    expect(receipt).toEqual({ tone: "error", text: `Recorded for Send invoice, but it didn't start. ${message}` })
    // Without Core's code and message, the generic pending wording stays.
    expect(approvalReceipt("Send invoice", { status: "pending_approval", reason: "x" }).text).toMatch(/Another approver/)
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
  it("refuses a link naming another API; an unknown web-app origin falls back to production", () => {
    expect(parseHandoffLink(
      "gravitre://auth?handoff_id=HHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHH&org_id=o&code=abc%20def&api_base=https://evil.example.com",
      PRODUCTION_PROFILE,
    )).toBeNull()
    const link = parseHandoffLink(
      "gravitre://auth?handoff_id=HHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHH&org_id=o&code=abc%20def&app_base=http://gravitre.app",
      PRODUCTION_PROFILE,
    )
    expect(link?.code).toBe("ABCDEF")
    expect(link?.apiBase).toBe("https://gravitre-saas-backend-production.up.railway.app")
    expect(link?.appBase).toBe("https://gravitre.app")
  })

  it("ignores links that are not sign-in links, lack a handoff, or carry a token", () => {
    expect(parseHandoffLink("gravitre://open?view=appr", PRODUCTION_PROFILE)).toBeNull()
    expect(parseHandoffLink("gravitre://auth?org_id=o", PRODUCTION_PROFILE)).toBeNull()
    expect(parseHandoffLink("https://gravitre.app/auth?handoff_id=HHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHH&org_id=o", PRODUCTION_PROFILE)).toBeNull()
    // The token-bearing link of older web pages is never accepted, even next to a valid handoff.
    expect(parseHandoffLink("gravitre://auth?access_token=t&org_id=o", PRODUCTION_PROFILE)).toBeNull()
    expect(parseHandoffLink("gravitre://auth?handoff_id=HHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHH&refresh_token=r&org_id=o", PRODUCTION_PROFILE)).toBeNull()
  })
})
