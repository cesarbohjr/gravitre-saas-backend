// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { SWRConfig } from "swr"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const api = vi.hoisted(() => ({ listVersions: vi.fn(), versionChanges: vi.fn(), activateVersion: vi.fn(), promoteVersion: vi.fn() }))
const person = vi.hoisted(() => ({ isWorkspaceAdmin: true }))
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
vi.mock("@/lib/api", () => ({ workflowsApi: api }))
vi.mock("@/lib/use-org-admin", () => ({ useOrgAdmin: () => person }))
vi.mock("sonner", () => ({ toast }))

import { WorkflowVersionsDialog } from "@/components/workflows/workflow-versions-dialog"

const version = (n: number, active = false) => ({ id: `v${n}`, version: n, created_at: "2027-01-01T10:00:00Z", created_by_name: "Ana", active })
const none = { added: [], removed: [], changed: [], order_changed: false }
let root: Root
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
const page = () => document.body.textContent ?? ""
const press = async (name: string) => {
  const found = [...document.querySelectorAll("button")].find((b) => (b.getAttribute("aria-label") ?? b.textContent) === name)
  if (!found) throw new Error(`no button ${name}: ${page()}`)
  await act(async () => found.click())
  await settle()
}
const open = async () => {
  await act(async () => root.render(<SWRConfig value={{ provider: () => new Map(), shouldRetryOnError: false }}><WorkflowVersionsDialog workflowId="w" onClose={vi.fn()} /></SWRConfig>))
  await settle()
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)
  person.isWorkspaceAdmin = true
  api.listVersions.mockResolvedValue({ versions: [version(2, true), version(1)] })
  root = createRoot(document.body.appendChild(document.createElement("div")))
})
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = "" })

describe("a workflow's versions", () => {
  it("shows what publishing an older one changes before anyone can publish it", async () => {
    let answer: (v: unknown) => void = () => {}
    api.versionChanges.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    api.activateVersion.mockResolvedValue({ active_version_id: "v1", version: 1 })
    await open()
    expect(document.querySelector('[aria-label="Publish version 2"]')).toBeNull()
    await press("Publish version 1")
    const publish = [...document.querySelectorAll("button")].find((b) => b.textContent === "Publish")!
    expect(publish.disabled).toBe(true)
    answer({ version: 1, environment: "production", published_version: 2, ...none, removed: ["Ask first"], same: false,
      changed: [{ step: "Change it", settings: [{ setting: "params.properties.deal_stage", from: "won", to: null }] }] })
    await settle()
    expect(api.versionChanges).toHaveBeenCalledWith("w", "v1", "production")
    for (const said of ["version 2, which is published there now", "Ask first is removed", "Deal stage: won", "not set", "aren't undone", "testing or running it from here publishes that instead"]) expect(page()).toContain(said)
    await press("Publish")
    expect(api.activateVersion).toHaveBeenCalledWith("w", "v1")
    expect(api.listVersions).toHaveBeenCalledTimes(2)
  })

  it("copies to the other environment without claiming it's in use", async () => {
    api.versionChanges.mockResolvedValue({ version: 2, environment: "staging", published_version: null, ...none, same: false })
    api.promoteVersion.mockResolvedValue({ target_version_id: "x", version: 1, environment: "staging" })
    await open()
    await press("Copy version 2 to Staging")
    expect(api.versionChanges).toHaveBeenCalledWith("w", "v2", "staging")
    expect(page()).toContain("No version is published in Staging yet.")
    await press("Copy to Staging")
    expect(api.promoteVersion).toHaveBeenCalledWith("w", "v2", "staging")
    expect(api.activateVersion).not.toHaveBeenCalled()
    expect(toast.success.mock.calls[0][1].description).toContain("isn't used until")
  })

  it("keeps publishing from someone who may not, and when what would change can't be read", async () => {
    person.isWorkspaceAdmin = false
    await open()
    expect(page()).toContain("Only owners and admins")
    expect(document.querySelector('[aria-label="Publish version 1"]')).toBeNull()
    await act(async () => root.unmount())
    document.body.innerHTML = ""
    root = createRoot(document.body.appendChild(document.createElement("div")))
    person.isWorkspaceAdmin = true
    api.versionChanges.mockRejectedValue(new Error("No answer"))
    await open()
    await press("Publish version 1")
    expect(document.querySelector('[role="alert"]')?.textContent).toContain("No answer")
    expect([...document.querySelectorAll("button")].find((b) => b.textContent === "Publish")!.disabled).toBe(true)
  })

  it("says when the server refuses and leaves the choice open", async () => {
    api.versionChanges.mockResolvedValue({ version: 1, environment: "production", published_version: 2, ...none, same: true })
    api.activateVersion.mockRejectedValue(new Error("Admin role required"))
    await open()
    await press("Publish version 1")
    expect(page()).toContain("does the same as version 2")
    await press("Publish")
    expect(toast.error).toHaveBeenCalledWith("The version wasn't published", { description: "Admin role required" })
    expect(page()).toContain("Publish version 1?")
  })
})
