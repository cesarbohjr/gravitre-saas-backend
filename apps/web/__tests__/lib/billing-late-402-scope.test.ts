// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("@/lib/auth-context", () => ({ getAccessToken: vi.fn(async () => "token") }))
vi.mock("@/lib/supabaseClient", () => ({ supabaseClient: { auth: { signOut: vi.fn() } } }))

import { fetcher, PlanRequiredApiError } from "@/lib/fetcher"
import { PLAN_REQUIRED_EVENT, persistPlanRequired, readStoredPlanRequired } from "@/lib/billing-plan-required"
import { invalidateOrgCache, ORG_STORAGE_KEY } from "@/lib/org-context"
import { ENVIRONMENT_STORAGE_KEY, invalidateEnvironmentCache } from "@/lib/environment-context"

/**
 * Core answers billing per org and environment. A 402 plan_required that arrives after the
 * workspace changed belongs to the old workspace: it must not block, upsell or be stored for
 * the new one. Local fixture only; no route or field beyond the existing 402 contract.
 */
const expired = {
  error: "plan_required",
  subscription_status: "trial_expired",
  message: "Your 7-day trial has ended.",
  upgrade_url: "/settings/billing",
}

function select(orgId: string, environment = "production") {
  window.localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ id: orgId, name: orgId }))
  window.localStorage.setItem(ENVIRONMENT_STORAGE_KEY, environment)
  invalidateOrgCache()
  invalidateEnvironmentCache()
}

/** Another tab changed the selection: only localStorage and a storage event reach this tab. */
function selectFromOtherTab(key: string, value: string) {
  const oldValue = window.localStorage.getItem(key)
  window.localStorage.setItem(key, value)
  invalidateOrgCache()
  invalidateEnvironmentCache()
  window.dispatchEvent(new StorageEvent("storage", { key, oldValue, newValue: value }))
}

let release: (() => void) | null = null
let sentHeaders: Headers | null = null
const events: unknown[] = []
const onPlanRequired = (event: Event) => events.push((event as CustomEvent).detail)

beforeEach(() => {
  window.localStorage.clear()
  window.sessionStorage.clear()
  events.length = 0
  sentHeaders = null
  window.addEventListener(PLAN_REQUIRED_EVENT, onPlanRequired)
  vi.stubGlobal(
    "fetch",
    vi.fn((_url: string, init: RequestInit) => {
      sentHeaders = new Headers(init.headers)
      return new Promise<Response>((resolve) => {
        release = () =>
          resolve(new Response(JSON.stringify(expired), { status: 402, headers: { "content-type": "application/json" } }))
      })
    }),
  )
})
afterEach(() => {
  window.removeEventListener(PLAN_REQUIRED_EVENT, onPlanRequired)
  vi.unstubAllGlobals()
  release = null
})

async function lateAnswer(switchWorkspace: () => void) {
  const pending = fetcher("/api/billing/status").catch((error) => error)
  await vi.waitFor(() => expect(sentHeaders).not.toBeNull())
  switchWorkspace()
  release!()
  return pending
}

describe("late 402 plan_required across workspace switches", () => {
  it("applies to the workspace it was sent for when nothing changed", async () => {
    select("org-a")
    const error = await lateAnswer(() => {})
    expect(sentHeaders!.get("x-org-id")).toBe("org-a")
    expect(error).toBeInstanceOf(PlanRequiredApiError)
    expect(events.length).toBeGreaterThan(0)
    expect(readStoredPlanRequired()).toEqual(expired)
  })

  it("is dropped after a switch in this tab", async () => {
    select("org-a")
    const error = await lateAnswer(() => select("org-b"))
    expect(error).toBeInstanceOf(PlanRequiredApiError)
    expect(events).toEqual([])
    expect(readStoredPlanRequired()).toBeNull()
    expect(window.sessionStorage.length).toBe(0)
  })

  it("is dropped after a switch made in another tab", async () => {
    select("org-a")
    await lateAnswer(() => selectFromOtherTab(ORG_STORAGE_KEY, JSON.stringify({ id: "org-b", name: "org-b" })))
    expect(events).toEqual([])
    expect(readStoredPlanRequired()).toBeNull()
  })

  it("is dropped after an environment switch in the same org", async () => {
    select("org-a", "production")
    const error = await lateAnswer(() => select("org-a", "staging"))
    expect(sentHeaders!.get("x-environment")).toBe("production")
    expect(error).toBeInstanceOf(PlanRequiredApiError)
    expect(events).toEqual([])
    expect(readStoredPlanRequired()).toBeNull()
  })

  it("does not overwrite the new workspace's own stored answer", async () => {
    select("org-a")
    const ownAnswer = { ...expired, subscription_status: "past_due", message: "org-b is past due" }
    await lateAnswer(() => {
      select("org-b")
      persistPlanRequired(ownAnswer)
    })
    expect(readStoredPlanRequired()).toEqual(ownAnswer)
    expect(events).toEqual([])
  })
})
