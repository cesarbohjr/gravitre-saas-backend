// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from "vitest"
import { clearStoredPlanRequired, persistPlanRequired, readStoredPlanRequired } from "@/lib/billing-plan-required"
import { ORG_STORAGE_KEY } from "@/lib/org-context"
import { ENVIRONMENT_STORAGE_KEY } from "@/lib/environment-context"

/** A plan-required answer comes from Core for one org and environment; another workspace must not inherit it. */
function select(orgId: string | null, environment = "production") {
  if (orgId) window.localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ id: orgId, name: orgId }))
  else window.localStorage.removeItem(ORG_STORAGE_KEY)
  window.localStorage.setItem(ENVIRONMENT_STORAGE_KEY, environment)
}

const expired = { error: "plan_required", subscription_status: "trial_expired", upgrade_url: "/settings/billing" }

describe("stored plan-required answer", () => {
  beforeEach(() => {
    window.localStorage.clear()
    window.sessionStorage.clear()
  })

  it("applies only in the workspace that received it", () => {
    select("org-a")
    persistPlanRequired(expired)
    expect(readStoredPlanRequired()).toEqual(expired)
    select("org-b")
    expect(readStoredPlanRequired()).toBeNull()
    select("org-a", "staging")
    expect(readStoredPlanRequired()).toBeNull()
    select("org-a")
    expect(readStoredPlanRequired()).toEqual(expired)
    clearStoredPlanRequired()
    expect(readStoredPlanRequired()).toBeNull()
  })

  it("ignores an answer stored before answers were scoped", () => {
    window.sessionStorage.setItem("gravitre-plan-required", JSON.stringify(expired))
    select("org-a")
    expect(readStoredPlanRequired()).toBeNull()
  })

  it("stores nothing without a selected workspace", () => {
    select(null)
    persistPlanRequired(expired)
    expect(window.sessionStorage.getItem("gravitre-plan-required")).toBeNull()
  })
})
