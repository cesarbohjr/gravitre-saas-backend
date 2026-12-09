// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { agentChoiceKey } from "../lib/agent-choice"
import { loadPrefs } from "../lib/prefs"
import { StoreProvider, useStore } from "../store"
import { AgentChip } from "../components/Composer"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/**
 * The agent picked for Ask and Voice belongs to one workspace and environment. Driven through the
 * real store and the real agent picker (AgentChip), with Core answers mocked per x-org-id.
 */
const sessionA: DesktopSession = {
  accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org_a", environment: "production",
  apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app",
}
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })
const AGENTS: Record<string, { id: string; name: string }[]> = {
  org_a: [{ id: "agt_a1", name: "Ava (A)" }, { id: "agt_a2", name: "Ari (A)" }],
  org_b: [{ id: "agt_b1", name: "Bea (B)" }],
}

let latest: ReturnType<typeof useStore> | null = null
function Probe() {
  latest = useStore()
  return null
}

let root: Root
let host: HTMLDivElement
let session: DesktopSession
let hold: Record<string, (() => void) | undefined>
let held: Set<string>
let caps: Record<string, string[]>

function render() {
  root.render(
    <StoreProvider session={session} onSession={(next) => { if (next) { session = next; render() } }}>
      <Probe />
      <AgentChip />
    </StoreProvider>,
  )
}

async function mount(s: DesktopSession = sessionA) {
  session = s
  host = document.createElement("div")
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => render())
}

const picker = () => host.querySelector("#agent-pick") as HTMLSelectElement
async function pick(value: string) {
  await act(async () => {
    picker().value = value
    picker().dispatchEvent(new Event("change", { bubbles: true }))
  })
}

beforeEach(() => {
  hold = {}
  held = new Set()
  caps = { org_a: ["approve_writes"], org_b: [] }
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const org = new Headers(init?.headers).get("x-org-id") || ""
    const key = `${org}:${new URL(url).pathname}`
    if (held.has(key)) await new Promise<void>((r) => (hold[key] = r))
    if (url.endsWith("/api/agents")) return json({ agents: AGENTS[org] ?? [] })
    if (url.endsWith("/api/org/role-permissions")) return json({ my_role: "member", my_capabilities: caps[org] ?? [] })
    if (url.endsWith("/api/auth/me")) return json({ email: `${org}@example.invalid`, organizations: [] })
    return json({})
  }))
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
  localStorage.clear()
  latest = null
})

describe("desktop agent choice per workspace", () => {
  it("keeps each workspace's choice and never carries one into another workspace", async () => {
    await mount()
    await vi.waitFor(() => expect(latest!.agents.map((a) => a.id)).toEqual(["agt_a1", "agt_a2"]))
    await pick("agt_a2")
    expect(latest!.agentId).toBe("agt_a2")
    expect(host.textContent).toContain("Ari (A)")

    await act(async () => latest!.switchWorkspace("org_b"))
    // Immediately after the switch: nothing from A, neither the choice nor A's agents.
    expect(latest!.agentId).toBe("")
    expect(latest!.agents.some((a) => a.id.startsWith("agt_a"))).toBe(false)
    await vi.waitFor(() => expect(latest!.agents.map((a) => a.id)).toEqual(["agt_b1"]))
    expect(latest!.agentId).toBe("")
    expect(picker().value).toBe("")
    await pick("agt_b1")
    expect(latest!.agentId).toBe("agt_b1")

    await act(async () => latest!.switchWorkspace("org_a"))
    await vi.waitFor(() => expect(latest!.agents.map((a) => a.id)).toEqual(["agt_a1", "agt_a2"]))
    expect(latest!.agentId).toBe("agt_a2")
    expect(localStorage.getItem(agentChoiceKey("org_a", "production"))).toBe("agt_a2")
    expect(localStorage.getItem(agentChoiceKey("org_b", "production"))).toBe("agt_b1")
  })

  it("keeps production and staging choices apart in the same workspace", () => {
    expect(agentChoiceKey("org_a", "production")).not.toBe(agentChoiceKey("org_a", "staging"))
  })

  it("drops a late agent list, account and role answer from the previous workspace", async () => {
    held = new Set(["org_a:/api/agents", "org_a:/api/org/role-permissions", "org_a:/api/auth/me"])
    await mount()
    await vi.waitFor(() => expect(hold["org_a:/api/agents"]).toBeTypeOf("function"))
    await act(async () => latest!.switchWorkspace("org_b"))
    await vi.waitFor(() => expect(latest!.agents.map((a) => a.id)).toEqual(["agt_b1"]))
    await vi.waitFor(() => expect(latest!.caps).toEqual([]))
    expect(latest!.canApprove).toBe(false)

    await act(async () => {
      for (const release of Object.values(hold)) release?.()
      await new Promise((r) => setTimeout(r, 30))
    })
    expect(latest!.agents.map((a) => a.id)).toEqual(["agt_b1"])
    // A's role answer (approve_writes) must not give B approve controls.
    expect(latest!.caps).toEqual([])
    expect(latest!.canApprove).toBe(false)
    expect(latest!.me?.email ?? "").not.toContain("org_a")
  })

  it("falls back to the default agent when the stored choice isn't one of this workspace's agents", async () => {
    localStorage.setItem(agentChoiceKey("org_a", "production"), "agt_deleted")
    await mount()
    await vi.waitFor(() => expect(latest!.agents.length).toBe(2))
    expect(latest!.agentId).toBe("")
    expect(picker().value).toBe("")
  })

  it("forgets every workspace's choice at sign-out", async () => {
    localStorage.setItem(agentChoiceKey("org_b", "staging"), "agt_b1")
    await mount()
    await vi.waitFor(() => expect(latest!.agents.length).toBe(2))
    await pick("agt_a1")
    await act(async () => latest!.signOut())
    expect(Object.keys(localStorage).filter((k) => k.startsWith("gravitre.desktop.agent:"))).toEqual([])
  })

  it("drops the old computer-wide choice instead of assigning it to a workspace", () => {
    localStorage.setItem("gravitre.desktop.prefs", JSON.stringify({ agentId: "agt_a1", theme: "dark" }))
    const prefs = loadPrefs() as unknown as Record<string, unknown>
    expect(prefs.agentId).toBeUndefined()
    expect(prefs.theme).toBe("dark")
  })
})
