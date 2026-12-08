// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

/** Admin answers belong to the selected org only (Core's require_admin: owner/admin there, or platform admin). */
type SwrResult = { data?: unknown; error?: unknown; isLoading: boolean }
const mocks = vi.hoisted(() => ({ responses: {} as Record<string, SwrResult>, orgId: "org-client" }))
vi.mock("swr", () => ({
  default: (key: string | null) => (key ? mocks.responses[key] ?? { isLoading: true } : { isLoading: false }),
  mutate: vi.fn(),
}))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: { id: "user-1" }, loading: false }) }))
vi.mock("@/lib/fetcher", () => ({ fetcher: vi.fn() }))
vi.mock("@/lib/org-context", () => ({ getQuickOrgId: () => mocks.orgId }))

import { useOrgAdmin, type OrgAdminState } from "@/lib/use-org-admin"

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
