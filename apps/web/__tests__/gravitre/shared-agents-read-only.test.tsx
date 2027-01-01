// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

const who = vi.hoisted(() => ({ isWorkspaceAdmin: false, confirmed: true }))
vi.mock("@/lib/use-org-admin", () => ({ useOrgAdmin: () => who }))
vi.mock("@/components/gravitre/ai-workspace-provider", () => ({ useGravitreAIWorkspace: () => ({}), usePublishGravitreAISelection: vi.fn() }))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => saved.user }))
vi.mock("@/lib/org-context", () => ({ ensureSelectedOrg: async () => "org" }))
vi.mock("next/navigation", () => ({ useSearchParams: () => saved.search, useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/" }))
const saved = vi.hoisted(() => ({
  rules: { data: { instructions: [{ id: "i", name: "Price floor", content: "Never discount", kind: "guardrail", is_active: true }] }, mutate: () => undefined },
  other: { data: { agents: [] }, mutate: () => undefined },
  user: { user: { id: "u" } },
  search: new URLSearchParams(),
}))
vi.mock("swr", () => ({ default: (key: string | null) => (key === "training/instructions" ? saved.rules : saved.other) }))

import { InstructionsPage } from "@/components/agents/suite/instructions-page"
import { agentWriteRefused, syncOperatorEdit } from "@/lib/agent-operator-mirror"

let root: Root
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  document.body.innerHTML = "<div id=app></div>"
  root = createRoot(document.getElementById("app")!)
})
afterEach(() => act(() => root.unmount()))

async function show(isWorkspaceAdmin: boolean) {
  who.isWorkspaceAdmin = isWorkspaceAdmin
  await act(async () => root.render(<InstructionsPage />))
  return [...document.querySelectorAll("button")].map((b) => b.getAttribute("aria-label") ?? b.textContent ?? "").filter((name) => /^(Create|Delete|Use template)/.test(name))
}
const disabled = () => document.querySelector('[aria-label="Switch off Price floor"]')!.hasAttribute("disabled")

it("shows a member the rules in force and nothing to change them with", async () => {
  expect(await show(false)).toEqual([])
  expect(document.body.textContent).toContain("Never discount")
  expect(document.body.textContent).toContain("Only an owner or admin can change")
  expect(disabled()).toBe(true)
})

it("leaves an admin every control", async () => {
  expect(await show(true)).toEqual(expect.arrayContaining(["Create instruction", "Delete Price floor", "Use template"]))
  expect(disabled()).toBe(false)
})

it("says plainly that the database refused, and copies only looks for an edit to looks", async () => {
  expect(agentWriteRefused({ code: "42501", message: "raw" })).toEqual({ body: { error: "Only an owner or admin can change this agent." }, status: 403 })
  expect(agentWriteRefused({ message: "down" }).status).toBe(500)
  const wrote: Array<[string, Record<string, unknown>]> = []
  const table = {
    upsert: async (row: Record<string, unknown>) => (wrote.push(["upsert", row]), { error: null }),
    update: (row: Record<string, unknown>) => (wrote.push(["update", row]), { eq: () => ({ eq: async () => ({ error: null }) }) }),
  }
  const client = { from: () => table }
  await syncOperatorEdit(client, "org", { id: "a", name: "A" }, { avatar_url: "x", updated_at: "now" }, "u")
  await syncOperatorEdit(client, "org", { id: "a", name: "A" }, { voice_profile: {}, updated_at: "now" }, "u")
  await syncOperatorEdit(client, "org", { id: "a", name: "A" }, { purpose: "new", avatar_url: "x" }, "u")
  expect(wrote.map(([kind]) => kind)).toEqual(["update", "upsert"])
  expect(Object.keys(wrote[0][1]).sort()).toEqual(["avatar_url", "updated_at"])
})
