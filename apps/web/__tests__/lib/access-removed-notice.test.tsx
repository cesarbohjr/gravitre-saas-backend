// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot } from "react-dom/client"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({ auth: { user: { id: "u" } as { id: string } | null, loading: false }, error: vi.fn(), dismiss: vi.fn(), orgs: [] as { id: string; name: string }[] }))
vi.mock("sonner", () => ({ toast: { error: mocks.error, dismiss: mocks.dismiss } }))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => mocks.auth }))
vi.mock("@/lib/api", () => ({ organizationsApi: { list: async () => ({ organizations: mocks.orgs }) }, authApi: { me: async () => ({}) } }))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

import { AccessRemovedNotice } from "@/components/gravitre/access-removed-notice"
import { ACCESS_REMOVED_MESSAGE } from "@/lib/api-error-message"
import { ensureSelectedOrg, getSelectedOrgFromStorage, recoverSelectedOrgAfterMembershipDenied, setSelectedOrgInStorage, wasAccessRemoved } from "@/lib/org-context"

const mounted: (() => void)[] = []
async function mount() {
  const root = createRoot(document.createElement("div"))
  mounted.push(() => act(() => root.unmount()))
  await act(async () => root.render(<AccessRemovedNotice />))
}
beforeEach(() => {
  window.localStorage.clear()
  vi.clearAllMocks()
  mocks.auth = { user: { id: "u" }, loading: false }
  mocks.orgs = []
})
afterEach(() => mounted.splice(0).forEach((unmount) => unmount()))

const A = { id: "org-a", name: "A" }
const B = { id: "org-b", name: "B" }
/** Signed in to A, which the person's memberships confirm, then refused with these memberships left. */
async function removedFromA(left: { id: string; name: string }[]) {
  setSelectedOrgInStorage(A)
  mocks.orgs = [A, B]
  await ensureSelectedOrg(true)
  mocks.orgs = left
  await act(async () => void (await recoverSelectedOrgAfterMembershipDenied()))
}

it.each([[[], undefined], [[B], "You're now in B."]] as const)("says so after a removal, whatever workspace is left (%#)", async (left, description) => {
  await mount()
  expect(mocks.error).not.toHaveBeenCalled()
  await removedFromA([...left])
  expect(mocks.error).toHaveBeenLastCalledWith(ACCESS_REMOVED_MESSAGE, expect.objectContaining({ duration: Infinity, description }))
  mocks.dismiss.mockClear()
  act(() => setSelectedOrgInStorage({ id: "org-c", name: "C" }))
  expect(wasAccessRemoved()).toBe(false)
  expect(mocks.dismiss).toHaveBeenCalled()
})

it("reaches a tab that was refused nothing itself", async () => {
  await mount()
  window.localStorage.setItem("gravitre:accessRemoved", "1")
  act(() => void window.dispatchEvent(new Event("storage")))
  expect(mocks.error).toHaveBeenCalledTimes(1)
})

it("doesn't claim it for a workspace another account left behind, and forgets at sign-out", async () => {
  mocks.orgs = [B]
  await ensureSelectedOrg(true)
  window.localStorage.setItem("gravitre:selectedOrg", JSON.stringify(A))
  await mount()
  await act(async () => void (await recoverSelectedOrgAfterMembershipDenied()))
  expect(mocks.error).not.toHaveBeenCalled()
  window.localStorage.setItem("gravitre:accessRemoved", "1")
  mocks.auth = { user: null, loading: false }
  await mount()
  expect(wasAccessRemoved()).toBe(false)
  expect(mocks.error).not.toHaveBeenCalled()
})

it.each(["org-b", "org-c"])("ignores a late refusal for a workspace that is no longer selected (now %s)", async (now) => {
  await mount()
  if (now === "org-b") await removedFromA([B])
  else setSelectedOrgInStorage({ id: now, name: "C" })
  const told = wasAccessRemoved()
  await act(async () => expect(await recoverSelectedOrgAfterMembershipDenied("org-a")).toBeNull())
  expect(getSelectedOrgFromStorage()?.id).toBe(now)
  expect(wasAccessRemoved()).toBe(told)
  expect(told).toBe(now === "org-b")
})
