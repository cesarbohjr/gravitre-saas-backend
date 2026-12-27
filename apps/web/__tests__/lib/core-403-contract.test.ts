/** @vitest-environment jsdom */
/**
 * Core returns 403 on purpose for several reasons. Only "not a member of the requested
 * organization" means the selected workspace is stale; every other 403 (a missing role
 * capability, admin-only, owner-only, plan gates) must reach the person as Core wrote it,
 * with no workspace change and no retry.
 */
import { readFileSync } from "node:fs"
import path from "node:path"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { extractApiErrorMessage } from "@/lib/api-error-message"

const repo = path.resolve(__dirname, "../../../..")
const core = (p: string) => readFileSync(path.join(repo, p), "utf8")
const ORG_STORAGE_KEY = "gravitre:selectedOrg"

const CAPABILITY_DENIED = "Your role doesn't allow this (run plays). Ask an admin to change it in Trust & Safety > Role permissions."
const INTENTIONAL_403 = [
  CAPABILITY_DENIED,
  "Admin role required",
  "Only an owner can transfer ownership",
  "Not a member of this organization",
  "SCIM is available on Command tier only",
  "Organization context required",
]

describe("Core 403 wording the client depends on", () => {
  it("the stale-workspace message the client recovers from is Core's exact wording", () => {
    expect(core("backend/app/auth/dependencies.py")).toContain('detail="Not a member of the requested organization"')
    expect(core("apps/web/lib/api-error-message.ts")).toContain("/not a member of the requested organization/i")
  })

  it("Core's role-denial explanation is shown as written", () => {
    const source = core("backend/app/auth/org_role_permissions.py")
    expect(source).toContain(`Your role doesn't allow this ({label}). Ask an admin to change it in Trust & Safety > Role permissions.`)
    expect(extractApiErrorMessage({ detail: CAPABILITY_DENIED })).toBe(CAPABILITY_DENIED)
  })
})

describe("apiFetch on an intentional 403", () => {
  const calls: Array<{ method: string; org: string | null }> = []
  const recover = vi.fn()
  let detail = ""

  beforeEach(() => {
    vi.resetModules()
    calls.length = 0
    recover.mockReset()
    window.localStorage.clear()
    window.localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ id: "org-a", name: "Workspace A" }))
    vi.doMock("@/lib/auth-context", () => ({ getAccessToken: vi.fn().mockResolvedValue("token") }))
    vi.doMock("@/lib/supabaseClient", () => ({ supabaseClient: { auth: { getUser: vi.fn() } } }))
    vi.doMock("@/lib/org-context", async (importOriginal) => ({
      ...(await importOriginal<typeof import("@/lib/org-context")>()),
      recoverSelectedOrgAfterMembershipDenied: recover,
    }))
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init: RequestInit) => {
        calls.push({ method: String(init.method ?? "GET"), org: new Headers(init.headers).get("x-org-id") })
        return new Response(JSON.stringify({ detail }), { status: 403, headers: { "content-type": "application/json" } })
      }),
    )
  })
  afterEach(() => vi.unstubAllGlobals())

  it.each(INTENTIONAL_403)("“%s”: no workspace change, no retry, Core's words returned", async (message) => {
    detail = message
    const { apiFetch } = await import("@/lib/fetcher")
    for (const method of ["GET", "POST"]) {
      calls.length = 0
      const response = await apiFetch("/api/plays", { method })
      expect(response.status).toBe(403)
      expect(extractApiErrorMessage(await response.json())).toBe(message)
      expect(calls).toEqual([{ method, org: "org-a" }])
    }
    expect(recover).not.toHaveBeenCalled()
    expect(JSON.parse(window.localStorage.getItem(ORG_STORAGE_KEY)!).id).toBe("org-a")
  })
})
