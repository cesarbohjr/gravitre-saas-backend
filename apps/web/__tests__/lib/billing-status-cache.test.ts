// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from "vitest"
import { clearCachedBillingStatus, readCachedBillingStatus, writeCachedBillingStatus } from "@/lib/billing-status-cache"
import { ORG_STORAGE_KEY } from "@/lib/org-context"
import { ENVIRONMENT_STORAGE_KEY } from "@/lib/environment-context"

/** Core answers billing status per org and environment; the shell's cache must not cross workspaces. */
function select(orgId: string | null, environment = "production") {
  if (orgId) window.localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ id: orgId, name: orgId }))
  else window.localStorage.removeItem(ORG_STORAGE_KEY)
  window.localStorage.setItem(ENVIRONMENT_STORAGE_KEY, environment)
}

const paid = { canAccessApp: true, billingStatus: "active", trialEndsAt: null }

describe("billing status cache", () => {
  beforeEach(() => window.localStorage.clear())

  it("returns the cached status only in the workspace it was saved for", () => {
    select("org-a")
    writeCachedBillingStatus("user-1", paid)
    expect(readCachedBillingStatus("user-1")).toEqual(paid)

    select("org-b")
    expect(readCachedBillingStatus("user-1")).toBeUndefined()

    select("org-a", "staging")
    expect(readCachedBillingStatus("user-1")).toBeUndefined()

    select("org-a")
    expect(readCachedBillingStatus("user-2")).toBeUndefined()
  })

  it("caches nothing without a selected workspace", () => {
    select(null)
    writeCachedBillingStatus("user-1", paid)
    expect(readCachedBillingStatus("user-1")).toBeUndefined()
    expect(Object.keys(window.localStorage).some((k) => k.startsWith("gravitre-billing-status:"))).toBe(false)
  })

  it("never serves the unscoped per-user entry from before, and removes it", () => {
    window.localStorage.setItem("gravitre-billing-status:user-1", JSON.stringify({ savedAt: Date.now(), value: paid }))
    select("org-a")
    expect(readCachedBillingStatus("user-1")).toBeUndefined()
    writeCachedBillingStatus("user-1", paid)
    expect(window.localStorage.getItem("gravitre-billing-status:user-1")).toBeNull()
  })

  it("clears the current workspace's entry", () => {
    select("org-a")
    writeCachedBillingStatus("user-1", paid)
    clearCachedBillingStatus("user-1")
    expect(readCachedBillingStatus("user-1")).toBeUndefined()
  })
})
