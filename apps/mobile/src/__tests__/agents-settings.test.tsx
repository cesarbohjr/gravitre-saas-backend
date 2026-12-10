// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { AgentJob, Agent } from "@companion/api"
import { Agents, agentStatus } from "../screens/Agents"
import { Settings } from "../screens/Settings"
import { AccountSheet } from "../ui/AccountSheet"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let host: HTMLDivElement
let root: Root
beforeEach(() => { host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
afterEach(() => { act(() => root.unmount()); host.remove() })
const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes(text) || b.getAttribute("aria-label") === text) as HTMLButtonElement | undefined
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })

const AGENTS: Agent[] = [
  { id: "ag-1", name: "Ava Chen", role: "Outreach", status: "active", department: "Sales" },
  { id: "ag-2", name: "Rhea", role: null, status: "error", department: null },
  { id: "ag-3", name: "Odin", role: "Finance", status: "paused", department: "Finance" },
]
const job = (jobId: string, agentId: string, status: string, objective: string, extra: Record<string, unknown> = {}): AgentJob => ({
  jobId, kind: "agent_task", status, error: null, finishedAt: null, createdAt: `2026-12-10T10:0${jobId.slice(1)}:00Z`,
  result: { agent_id: agentId, agent_name: "x", task: { description: objective }, ...extra },
})
const JOBS = [
  job("j1", "ag-1", "running", "Northwind outreach"),
  job("j2", "ag-1", "completed", "Send intro email", { requires_approval: true }),
  job("j3", "ag-1", "completed", "Q3 list"),
  job("j4", "ag-3", "failed", "Reconcile invoices"),
]

describe("agent status", () => {
  it("names Core's statuses plainly and keeps an unknown one as Core wrote it", () => {
    expect(agentStatus("active").label).toBe("Active")
    expect(agentStatus("error").label).toBe("Needs attention")
    expect(agentStatus("paused").label).toBe("Paused")
    expect(agentStatus("draft").label).toBe("Draft")
    expect(agentStatus("disabled").label).toBe("Off")
    expect(agentStatus("warming_up").label).toBe("Warming up")
    expect(agentStatus(null).label).toBe("Status unknown")
  })
})

describe("Agents", () => {
  it("lists Core's agents with their status and what each is working on, and opens one", async () => {
    const api = { agents: vi.fn(async () => AGENTS), jobs: vi.fn(async () => JOBS) }
    const openWeb = vi.fn()
    await act(async () => root.render(<Agents api={api} stillCurrent={() => true} openWeb={openWeb} onBack={() => {}} />))
    await flush()
    const rows = [...host.querySelectorAll(".ag-row")]
    expect(rows.map((r) => r.querySelector(".ap-title")?.textContent)).toEqual(["Ava Chen", "Rhea", "Odin"])
    expect(rows[0].textContent).toContain("Outreach · Sales")
    expect(rows[0].textContent).toContain("1 running · 1 needs you")
    expect(rows[1].querySelector(".pill")?.textContent).toBe("Needs attention")
    expect(rows[2].textContent).toContain("1 needs attention")

    await act(async () => (rows[0] as HTMLButtonElement).click())
    expect(host.querySelector("#agent-heading")?.textContent).toBe("Ava Chen")
    expect(document.activeElement?.id).toBe("agent-heading")
    const items = [...host.querySelectorAll(".ag-job")].map((li) => li.textContent)
    expect(items).toHaveLength(3)
    expect(items[0]).toContain("Send intro email")
    expect(items[0]).toContain("Needs approval")
    expect(host.textContent).toContain("Decide on these in Assignments.")
    await act(async () => button("Open on gravitre.app")!.click())
    expect(openWeb).toHaveBeenCalledWith("/agents/ag-1")
    await act(async () => button("Back to agents")!.click())
    expect(host.querySelectorAll(".ag-row")).toHaveLength(3)
  })

  it("shows Core's refusal instead of an empty list, and never shows another workspace's answer", async () => {
    let current = true
    const api = { agents: vi.fn(async () => { throw new Error("Couldn't load agents") }), jobs: vi.fn(async () => JOBS) }
    await act(async () => root.render(<Agents api={api} stillCurrent={() => current} openWeb={() => {}} onBack={() => {}} />))
    await flush()
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("Couldn't load agents")
    expect(host.textContent).not.toContain("No agents")

    act(() => root.unmount()); root = createRoot(host)
    current = false
    const late = { agents: vi.fn(async () => AGENTS), jobs: vi.fn(async () => JOBS) }
    await act(async () => root.render(<Agents api={late} stillCurrent={() => current} openWeb={() => {}} onBack={() => {}} />))
    await flush()
    expect(host.querySelectorAll(".ag-row")).toHaveLength(0)
  })

  it("keeps the agents when assignments can't be read, and says the counts are missing", async () => {
    const api = { agents: vi.fn(async () => AGENTS), jobs: vi.fn(async () => { throw new Error("down") }) }
    await act(async () => root.render(<Agents api={api} stillCurrent={() => true} openWeb={() => {}} onBack={() => {}} />))
    await flush()
    expect(host.querySelectorAll(".ag-row")).toHaveLength(3)
    expect(host.textContent).toContain("What each agent is working on couldn't be loaded.")
    expect(host.querySelector(".ag-row")?.textContent).not.toMatch(/running|needs you/)
  })

  it("says so when the workspace has no agents", async () => {
    const api = { agents: vi.fn(async () => []), jobs: vi.fn(async () => []) }
    await act(async () => root.render(<Agents api={api} stillCurrent={() => true} openWeb={() => {}} onBack={() => {}} />))
    await flush()
    expect(host.textContent).toContain("No agents in this workspace yet.")
  })
})

describe("Settings", () => {
  const base = { version: "0.1.0", profile: "production" as const, persistence: "secure" as const, openWeb: () => {}, onBack: () => {} }

  it("says what this phone does today, and what it doesn't do yet", async () => {
    await act(async () => root.render(<Settings {...base} microphone={async () => "granted"} />))
    await flush()
    expect(host.querySelector("#settings-heading")?.textContent).toBe("Settings")
    const text = host.textContent ?? ""
    expect(text).toContain("Remembered securely on this phone")
    expect(text).toContain("Version 0.1.0")
    expect(text).not.toContain("QA")
    expect(text).toContain("Follows your phone")
    expect(text).toContain("Allowed")
    expect(text).toMatch(/Notifications.*Not on the phone yet/)
    expect(text).toMatch(/Driving mode.*Not available yet/)
    // No switch pretends to turn on something the phone can't do.
    expect(host.querySelector('[role="switch"], input[type="checkbox"]')).toBeNull()
  })

  it("names the QA build, a session kept only for this launch, and a blocked microphone", async () => {
    await act(async () => root.render(<Settings {...base} profile="qa" persistence="this_launch_only" microphone={async () => "denied"} />))
    await flush()
    const text = host.textContent ?? ""
    expect(text).toContain("Gravitre QA")
    expect(text).toContain("Only until you close the app")
    expect(text).toContain("Off. Turn it on in your phone's Settings to use Talk.")
  })

  it("opens the web pages for what the phone can't change, and goes back", async () => {
    const openWeb = vi.fn()
    const onBack = vi.fn()
    await act(async () => root.render(<Settings {...base} openWeb={openWeb} onBack={onBack} microphone={async () => "unknown"} />))
    await flush()
    expect(host.textContent).toContain("Asked the first time you talk")
    await act(async () => button("Workspace and team")!.click())
    expect(openWeb).toHaveBeenCalledWith("/settings")
    await act(async () => button("Back")!.click())
    expect(onBack).toHaveBeenCalledTimes(1)
  })
})

describe("account sheet links", () => {
  it("opens Agents and Settings from the account sheet", async () => {
    const onOpen = vi.fn()
    await act(async () => root.render(<AccountSheet me={null} workspace="Acme" role="admin" onSignOut={() => {}} onClose={() => {}} onOpen={onOpen} />))
    await act(async () => button("Agents")!.click())
    expect(onOpen).toHaveBeenCalledWith("agents")
    await act(async () => button("Settings")!.click())
    expect(onOpen).toHaveBeenCalledWith("settings")
  })
})
