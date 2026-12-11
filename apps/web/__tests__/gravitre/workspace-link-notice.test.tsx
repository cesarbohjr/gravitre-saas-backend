// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const nav = vi.hoisted(() => ({ query: "", replace: vi.fn() }))
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.query),
  usePathname: () => "/runs/r1",
  useRouter: () => ({ replace: nav.replace }),
}))
const ws = vi.hoisted(() => ({
  orgId: "org_a" as string | null,
  environment: "production" as "production" | "staging",
  memberOrgs: [{ id: "org_a", name: "Northwind" }, { id: "org_b", name: "Contoso" }] as { id: string; name: string }[],
  switchOrg: vi.fn(async () => {}),
  selectEnvironment: vi.fn(),
}))
vi.mock("@/components/gravitre/workspace-switcher", () => ({
  useWorkspaceIdentity: () => ({ ...ws, isSwitchingOrg: false }),
}))

import { useLinkedWorkspaceLock, WorkspaceLinkNotice } from "@/components/gravitre/workspace-link-notice"

let host: HTMLDivElement
let root: Root
function render(query: string) {
  nav.query = query
  act(() => root.render(<WorkspaceLinkNotice />))
}
const text = () => host.textContent ?? ""
const button = () => host.querySelector("button")

beforeEach(() => {
  host = document.createElement("div")
  root = createRoot(host)
  nav.replace.mockClear()
  ws.switchOrg.mockClear()
  ws.selectEnvironment.mockClear()
  ws.orgId = "org_a"
  ws.environment = "production"
})
afterEach(() => act(() => root.unmount()))

describe("links from Gravitre for desktop", () => {
  it("shows nothing for an untagged link", () => {
    render("tab=steps")
    expect(text()).toBe("")
  })

  it("drops the tags silently when the link is for the active workspace", () => {
    render("tab=steps&ws=org_a&env=production")
    expect(text()).toBe("")
    expect(nav.replace).toHaveBeenCalledWith("/runs/r1?tab=steps", { scroll: false })
  })

  it("names the other workspace and switches only when asked", () => {
    render("ws=org_b&env=production")
    expect(text()).toContain("This link was opened from Gravitre for desktop for Contoso.")
    expect(ws.switchOrg).not.toHaveBeenCalled()
    act(() => button()!.click())
    expect(ws.switchOrg).toHaveBeenCalledWith("org_b", "Contoso")
  })

  it("never offers a workspace the person isn't a member of", () => {
    render("ws=org_zzz")
    expect(text()).toContain("for a workspace you aren't a member of here")
    expect(button()).toBeNull()
  })

  it("handles an environment-only difference", () => {
    render("ws=org_a&env=staging")
    expect(text()).toContain("for Staging. You're viewing Production")
    act(() => button()!.click())
    expect(ws.selectEnvironment).toHaveBeenCalledWith("staging")
    expect(ws.switchOrg).not.toHaveBeenCalled()
  })
})

describe("pages that write, opened from a desktop link", () => {
  function lockFor(query: string): boolean {
    nav.query = query
    let locked: boolean | null = null
    function Probe() {
      locked = useLinkedWorkspaceLock()
      return null
    }
    act(() => root.render(<Probe />))
    return locked!
  }

  it("lock while the link's workspace or environment isn't the active one, or isn't known yet", () => {
    expect(lockFor("")).toBe(false)
    expect(lockFor("ws=org_a&env=production")).toBe(false)
    expect(lockFor("ws=org_b&env=production")).toBe(true)
    expect(lockFor("ws=org_a&env=staging")).toBe(true)
    ws.orgId = null
    expect(lockFor("ws=org_a")).toBe(true)
  })
})
