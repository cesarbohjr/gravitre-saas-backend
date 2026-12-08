// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

/** Admin answers belong to the selected org only (Core's require_admin: owner/admin there, or platform admin). */
type SwrResult = { data?: unknown; error?: unknown; isLoading: boolean }
const mocks = vi.hoisted(() => ({ responses: {} as Record<string, SwrResult>, orgId: "org-client" as string | null }))
vi.mock("swr", () => ({
  default: (key: string | null) => (key ? mocks.responses[key] ?? { isLoading: true } : { isLoading: false }),
  mutate: vi.fn(),
}))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: { id: "user-1" }, loading: false }) }))
vi.mock("@/lib/fetcher", () => ({ fetcher: vi.fn() }))
vi.mock("@/lib/org-context", () => ({
  getQuickOrgId: () => mocks.orgId,
  getSelectedOrgFromStorage: () => (mocks.orgId === null ? null : { id: mocks.orgId, name: "Selected" }),
  invalidateOrgCache: vi.fn(),
  ORG_STORAGE_KEY: "gravitre:selectedOrg",
}))

import { useOrgAdmin, type OrgAdminState } from "@/lib/use-org-admin"
import { WORKSPACE_SCOPE_CHANGED } from "@/lib/request-workspace-scope"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

function Probe() {
  return <pre>{JSON.stringify(useOrgAdmin())}</pre>
}
let root: Root
let container: HTMLDivElement
const render = () => act(() => root.render(<Probe />))
const state = (): OrgAdminState => JSON.parse(container.querySelector("pre")!.textContent!)
const answer = (lite: unknown, me: unknown) => {
  mocks.responses = {
    "/api/settings/lite-membership": { data: lite, isLoading: false },
    "/api/auth/me": { data: me, isLoading: false },
  }
}

beforeEach(() => {
  window.localStorage.clear()
  mocks.orgId = "org-client"
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
})
afterEach(() => {
  act(() => root.unmount())
  container.remove()
})

describe("useOrgAdmin in the selected workspace", () => {
  it("does not treat admin of another org (an MSP's own org) as admin of the selected client org", () => {
    answer(
      { is_admin: false },
      {
        org_id: "org-client",
        role: "member",
        platformAdmin: false,
        organizations: [
          { id: "org-msp", role: "owner" },
          { id: "org-client", role: "member" },
        ],
      },
    )
    render()
    expect(state()).toMatchObject({ isAdmin: false, isWorkspaceAdmin: false, confirmed: true })
  })

  it("grants workspace admin for owner/admin of the selected org", () => {
    answer({ is_admin: true }, { org_id: "org-client", role: "admin", organizations: [{ id: "org-client", role: "admin" }] })
    render()
    expect(state()).toMatchObject({ isAdmin: true, isWorkspaceAdmin: true })
  })

  it("grants workspace admin to a platform admin, as require_admin does", () => {
    answer({ is_admin: false }, { org_id: "org-client", role: null, platformAdmin: true, organizations: [] })
    render()
    expect(state().isWorkspaceAdmin).toBe(true)
  })

  it("keeps a department manager out of require_admin controls", () => {
    answer({ is_admin: true }, { org_id: "org-client", role: "member", platformAdmin: false, organizations: [{ id: "org-client", role: "member" }] })
    render()
    expect(state()).toMatchObject({ isAdmin: true, isWorkspaceAdmin: false })
  })

  it("ignores an auth/me answer resolved for a different org", () => {
    answer({ is_admin: false }, { org_id: "org-msp", role: "owner", platformAdmin: false, organizations: [{ id: "org-msp", role: "owner" }] })
    render()
    expect(state()).toMatchObject({ isAdmin: false, isWorkspaceAdmin: false })
  })
})

describe("useOrgAdmin fails closed without an exact selected workspace", () => {
  const owner = (org_id: unknown, extra: Record<string, unknown> = {}) => ({
    org_id,
    role: "owner",
    platformAdmin: false,
    organizations: [{ id: "org-client", role: "owner" }],
    ...extra,
  })

  it("does not enable controls from an auth/me answer with no org_id", () => {
    answer({ is_admin: false }, owner(null))
    render()
    expect(state().isWorkspaceAdmin).toBe(false)
  })

  it("does not enable controls from an auth/me answer that omits org_id", () => {
    const me = owner(undefined)
    delete (me as Record<string, unknown>).org_id
    answer({ is_admin: false }, me)
    render()
    expect(state().isWorkspaceAdmin).toBe(false)
  })

  it("does not enable controls while no workspace is selected", () => {
    mocks.orgId = null
    answer({ is_admin: true }, owner("org-client"))
    render()
    expect(state().isWorkspaceAdmin).toBe(false)
  })

  it("treats an empty selected workspace id as no selection", () => {
    mocks.orgId = ""
    answer({ is_admin: true }, owner(""))
    render()
    expect(state().isWorkspaceAdmin).toBe(false)
  })

  it("keeps a platform admin out without a selected workspace, as require_admin needs org context", () => {
    mocks.orgId = null
    answer({ is_admin: false }, owner("org-client", { role: null, platformAdmin: true }))
    render()
    expect(state().isWorkspaceAdmin).toBe(false)
  })

  it("keeps a platform admin out when auth/me was resolved for another org", () => {
    answer({ is_admin: false }, owner("org-msp", { role: null, platformAdmin: true }))
    render()
    expect(state().isWorkspaceAdmin).toBe(false)
  })

  it("keeps controls off while auth/me is still in flight", () => {
    mocks.responses = { "/api/settings/lite-membership": { data: { is_admin: true }, isLoading: false } }
    render()
    expect(state().isWorkspaceAdmin).toBe(false)
  })

  it("drops controls on the next answer after a role downgrade", () => {
    answer({ is_admin: true }, owner("org-client"))
    render()
    expect(state().isWorkspaceAdmin).toBe(true)
    answer({ is_admin: false }, owner("org-client", { role: "member", organizations: [{ id: "org-client", role: "member" }] }))
    render()
    expect(state().isWorkspaceAdmin).toBe(false)
  })

  it("drops controls when the workspace switches (same tab or another tab) before auth/me answers for it", () => {
    answer({ is_admin: true }, owner("org-client"))
    render()
    expect(state().isWorkspaceAdmin).toBe(true)
    mocks.orgId = "org-other"
    render()
    expect(state().isWorkspaceAdmin).toBe(false)
    answer({ is_admin: false }, owner("org-other", { role: "member", organizations: [{ id: "org-other", role: "member" }] }))
    render()
    expect(state().isWorkspaceAdmin).toBe(false)
  })

  it("restores controls once auth/me confirms admin in the newly selected workspace", () => {
    mocks.orgId = "org-other"
    answer({ is_admin: true }, owner("org-other", { organizations: [{ id: "org-other", role: "admin" }], role: "admin" }))
    render()
    expect(state().isWorkspaceAdmin).toBe(true)
  })
})

describe("useOrgAdmin follows the selected workspace as it changes", () => {
  const meFor = (org: string, role: string) => ({ org_id: org, role, platformAdmin: false, organizations: [{ id: org, role }] })

  it("enables controls once a selection that was briefly empty is restored, without another render", () => {
    mocks.orgId = null
    answer({ is_admin: true }, meFor("org-client", "owner"))
    render()
    expect(state().isWorkspaceAdmin).toBe(false)
    mocks.orgId = "org-client"
    act(() => window.dispatchEvent(new Event(WORKSPACE_SCOPE_CHANGED)))
    expect(state().isWorkspaceAdmin).toBe(true)
  })

  it("drops controls when another tab selects a different workspace", () => {
    answer({ is_admin: true }, meFor("org-client", "owner"))
    render()
    expect(state().isWorkspaceAdmin).toBe(true)
    mocks.orgId = "org-other"
    act(() => window.dispatchEvent(new StorageEvent("storage", { key: "gravitre:selectedOrg" })))
    expect(state().isWorkspaceAdmin).toBe(false)
  })

  it("ignores storage events for unrelated keys", () => {
    answer({ is_admin: true }, meFor("org-client", "owner"))
    render()
    mocks.orgId = "org-other"
    act(() => window.dispatchEvent(new StorageEvent("storage", { key: "unrelated" })))
    expect(state().isWorkspaceAdmin).toBe(true)
  })
})
