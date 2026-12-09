// @vitest-environment jsdom
import React, { act, type ReactNode } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const state = vi.hoisted(() => ({
  keys: [] as unknown[], current: true, identityKey: '["u","[\\"org-a\\",\\"production\\"]"]' as string | null,
  onPartnerAction: undefined as undefined | ((a: string, p: unknown) => Promise<void>),
  revoke: vi.fn(), mutate: vi.fn(),
}))
vi.mock("swr", () => ({ default: (key: unknown) => { state.keys.push(key); return { data: key ? { partnerships: [{ id: "p1", status: "active" }], handoffs: [], grants: [], tasks: [] } : undefined, error: undefined, isLoading: false, mutate: state.mutate } } }))
vi.mock("@/components/agents/overlays/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock("@/components/gravitre/app-shell", () => ({ AppShell: ({ children }: { children: ReactNode }) => <main>{children}</main> }))
vi.mock("@/components/settings/settings-shell", () => ({ SettingsShell: ({ children }: { children: ReactNode }) => <div>{children}</div> }))
vi.mock("@/components/settings/settings-kit", () => ({ SetError: () => null, SetIco: () => null, SetNote: ({ children }: { children: ReactNode }) => <p>{children}</p>, SetSkeleton: () => null, SetStat: () => null, SetTabs: () => null }))
vi.mock("@/components/settings/federation-diagram", () => ({ FederationConsentDiagram: () => null }))
vi.mock("@/components/settings/federation-lists", () => ({
  PartnerList: ({ onAction }: { onAction: (a: string, p: unknown) => Promise<void> }) => { state.onPartnerAction = onAction; return <ul aria-label="partners" /> },
  GrantList: () => null, HandoffList: () => null, TaskList: () => null,
}))
vi.mock("@/components/settings/federation.css", () => ({}))
vi.mock("@/components/federation/invite-partner-dialog", () => ({ InvitePartnerDialog: () => null }))
vi.mock("@/components/federation/create-handoff-dialog", () => ({ CreateHandoffDialog: () => null }))
vi.mock("@/components/federation/propose-grant-dialog", () => ({ ProposeGrantDialog: () => null }))
vi.mock("@/components/federation/create-delegated-task-dialog", () => ({ CreateDelegatedTaskDialog: () => null }))
vi.mock("@/lib/api", () => ({ federationApi: { revokePartnership: state.revoke, acceptPartnership: vi.fn(), rejectPartnership: vi.fn(), listPartnerships: vi.fn(), listHandoffs: vi.fn(), listConnectorGrants: vi.fn(), listDelegatedTasks: vi.fn() } }))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ loading: false, user: { id: "u" } }) }))
vi.mock("@/lib/use-org-admin", () => ({ useOrgAdmin: () => ({ isAdmin: true, showAdmin: true }) }))
vi.mock("@/lib/settings-nav", () => ({ useSettingsSectionNav: () => vi.fn() }))
vi.mock("@/lib/org-context", () => ({ getSelectedOrgFromStorage: () => ({ id: "org-a" }) }))
vi.mock("next/link", () => ({ default: ({ children }: { children: ReactNode }) => <a>{children}</a> }))
vi.mock("@/lib/use-approval-workspace", () => ({
  useApprovalWorkspace: () => ({ identity: state.identityKey ? { userId: "u", workspace: "w", key: state.identityKey } : null, loading: false }),
  useActiveWorkspaceScope: () => ({ isCurrent: () => state.current, scope: { orgId: "org-a", environment: "production", isCurrent: () => state.current } }),
}))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

import FederationPage from "@/app/(app)/settings/federation/page"
import { toast } from "@/components/agents/overlays/toast"

let root: Root
let container: HTMLDivElement
beforeEach(() => {
  vi.clearAllMocks(); state.keys.length = 0; state.current = true; state.onPartnerAction = undefined
  state.identityKey = '["u","[\\"org-a\\",\\"production\\"]"]'
  container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container)
})
afterEach(() => { act(() => root.unmount()); container.remove() })
const render = async () => { await act(async () => { root.render(<FederationPage />) }) }

describe("Enterprise federation: lists and actions belong to one workspace", () => {
  it("every federation list is cached per signed-in user and workspace", async () => {
    await render()
    const keys = state.keys.filter(Boolean)
    expect(keys.length).toBeGreaterThanOrEqual(4)
    for (const key of keys) expect(JSON.stringify(key)).toContain("org-a")
  })

  it("without a resolved workspace nothing is read", async () => {
    state.identityKey = null
    await render()
    expect(state.keys.filter(Boolean)).toEqual([])
  })

  it("control: a revoke answered in the same workspace says so", async () => {
    state.revoke.mockResolvedValue({})
    await render()
    await act(async () => { await state.onPartnerAction!("revoke", { id: "p1", status: "active" }) })
    expect(toast.success).toHaveBeenCalledWith("Partnership revoked")
  })

  it("an action from a page whose workspace already changed sends nothing", async () => {
    await render()
    state.current = false
    await act(async () => { await state.onPartnerAction!("revoke", { id: "p1", status: "active" }) })
    expect(state.revoke).not.toHaveBeenCalled()
    expect(toast.error).toHaveBeenCalledWith("Nothing was sent, because your workspace or environment changed.")
  })

  it("a late answer after a workspace switch says nothing in the new workspace", async () => {
    let resolve!: (v: unknown) => void
    state.revoke.mockReturnValue(new Promise((r) => { resolve = r }))
    await render()
    const pending = state.onPartnerAction!("revoke", { id: "p1", status: "active" })
    state.current = false
    await act(async () => { resolve({}); await pending })
    expect(toast.success).not.toHaveBeenCalled()
    expect(state.mutate).not.toHaveBeenCalled()
  })
})
