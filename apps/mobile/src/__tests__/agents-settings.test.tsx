// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { AgentJob, Agent } from "@companion/api"
import { Agents, agentCounts, agentStatus, connectorName } from "../screens/Agents"
import { Settings } from "../screens/Settings"
import { AccountSheet, countLabel } from "../ui/AccountSheet"
import { applyPlatform } from "../lib/platform"
import { toAssignment } from "@companion/model"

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
  // Recent, relative to the clock the screen reads: a fixed date would fall out of "this week" a week later.
  jobId, kind: "agent_task", status, error: null, finishedAt: null, createdAt: new Date(Date.now() - 2 * 3_600_000 + Number(jobId.slice(1)) * 60_000).toISOString(),
  result: { agent_id: agentId, agent_name: "x", task: { description: objective }, ...extra },
})
const JOBS = [
  job("j1", "ag-1", "running", "Northwind outreach"),
  job("j2", "ag-1", "completed", "Send intro email", { requires_approval: true }),
  job("j3", "ag-1", "completed", "Q3 list"),
  job("j4", "ag-3", "failed", "Reconcile invoices"),
]

describe("agent status", () => {
  it("names Core's statuses plainly and puts an unknown one into words, and shows none when Core sent none", () => {
    expect(agentStatus("active")?.label).toBe("Active")
    expect(agentStatus("error")?.label).toBe("Needs attention")
    expect(agentStatus("paused")?.label).toBe("Paused")
    expect(agentStatus("draft")?.label).toBe("Draft")
    expect(agentStatus("disabled")?.label).toBe("Off")
    expect(agentStatus("warming_up")?.label).toBe("Warming up")
    expect(agentStatus(null)).toBeNull()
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
    // The three counts, from this agent's assignments only.
    const stats = [...host.querySelectorAll(".ag-stats li")].map((li) => li.textContent)
    expect(stats).toEqual(["1Needs you", "1Running", "1Done this week"])
    // What needs you is listed once, under Needs you, with Review; the rest under Assignments.
    const need = [...host.querySelectorAll(".ag-need")]
    expect(need).toHaveLength(1)
    expect(need[0].textContent).toContain("Send intro email")
    expect(need[0].textContent).toContain("Needs approval")
    const items = [...host.querySelectorAll(".ag-job:not(.ag-need)")].map((li) => li.textContent)
    expect(items).toHaveLength(2)
    expect(items.join()).not.toContain("Send intro email")
    expect(host.textContent).toContain("Decide on waiting work in Assignments.")
    // Without a way to open Assignments, there is no Review button to press.
    expect(button("Review")).toBeUndefined()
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

describe("agent page", () => {
  it("counts done work from the last seven days only", () => {
    const now = Date.parse("2026-12-10T12:00:00Z")
    const rows = [
      job("j1", "a", "completed", "new", {}),
      { ...job("j2", "a", "completed", "old"), createdAt: "2026-11-20T10:00:00Z" },
      job("j3", "a", "running", "r"),
      job("j4", "a", "completed", "w", { requires_approval: true }),
    ].map(toAssignment)
    expect(agentCounts(rows, now)).toEqual({ waiting: 1, running: 1, doneThisWeek: 1 })
  })

  it("names connectors as people know them and tidies unknown ones", () => {
    expect(connectorName("hubspot")).toBe("HubSpot")
    expect(connectorName("google_drive")).toBe("Google Drive")
    expect(connectorName("acme_crm")).toBe("Acme CRM")
  })

  it("shows the workspace and count, Review opens Assignments, and connectors show only when Core allows", async () => {
    const onReview = vi.fn()
    const openWeb = vi.fn()
    const agentTools = vi.fn(async (id: string) => (id === "ag-1" ? ["hubspot", "gmail"] : Promise.reject(new Error("403"))))
    const api = { agents: vi.fn(async () => AGENTS), jobs: vi.fn(async () => JOBS), agentTools }
    await act(async () => root.render(<Agents api={api} workspace="Acme Inc." stillCurrent={() => true} openWeb={openWeb} onReview={onReview} onBack={() => {}} />))
    await flush()
    expect(host.textContent).toContain("Acme Inc. · 3 agents")
    expect(host.textContent).toContain("Create and train agents on gravitre.app.")
    await act(async () => button("Agents on gravitre.app")!.click())
    expect(openWeb).toHaveBeenCalledWith("/agents")
    await act(async () => (host.querySelector(".ag-row") as HTMLButtonElement).click())
    await flush()
    expect(agentTools).toHaveBeenCalledWith("ag-1")
    expect([...host.querySelectorAll(".ag-tools li")].map((li) => li.textContent)).toEqual(["HubSpot", "Gmail"])
    await act(async () => button("Review")!.click())
    expect(onReview).toHaveBeenCalledTimes(1)
    // Another agent, where Core refuses its connectors: the section isn't shown at all.
    await act(async () => button("Back to agents")!.click())
    await act(async () => ([...host.querySelectorAll(".ag-row")][1] as HTMLButtonElement).click())
    await flush()
    expect(host.textContent).not.toContain("Can use")
  })

  it("drops a connector answer that arrives after the workspace changed", async () => {
    let current = true
    let release: (v: string[]) => void = () => {}
    const agentTools = vi.fn(() => new Promise<string[]>((r) => { release = r }))
    const api = { agents: vi.fn(async () => AGENTS), jobs: vi.fn(async () => JOBS), agentTools }
    await act(async () => root.render(<Agents api={api} stillCurrent={() => current} openWeb={() => {}} onBack={() => {}} />))
    await flush()
    await act(async () => (host.querySelector(".ag-row") as HTMLButtonElement).click())
    current = false
    await act(async () => release(["hubspot"]))
    await flush()
    expect(host.textContent).not.toContain("HubSpot")
  })
})

describe("Settings", () => {
  const lock = { status: { available: true, kind: "face" as const }, on: true, onChange: async () => null }
  const theme = { choice: "system" as const, onChange: () => {} }
  const base = { version: "0.1.0", profile: "production" as const, persistence: "secure" as const, lock, theme, openWeb: () => {}, onBack: () => {} }

  it("says what this phone does today, and what it doesn't do yet", async () => {
    await act(async () => root.render(<Settings {...base} microphone={async () => "granted"} />))
    await flush()
    expect(host.querySelector("#settings-heading")?.textContent).toBe("Settings")
    const text = host.textContent ?? ""
    expect(text).toContain("Kept in the iPhone Keychain")
    expect(host.querySelector(".set-ver")?.textContent).toBe("Gravitre 0.1.0")
    expect(text).not.toContain("QA")
    expect(text).toContain("Follows your iPhone")
    expect(text).toContain("Allowed")
    // What isn't on the phone yet is dimmed and marked Soon, never offered.
    const soon = [...host.querySelectorAll(".set-row.soon")].map((r) => r.querySelector(".srow-t")?.textContent)
    expect(soon).toEqual(["Alerts on this phone", "Driving mode"])
    expect(text).toContain("Driving mode will never approve anything.")
    expect(text).not.toMatch(/hands-free/i)
    // The only switch is one the phone really has: Face ID before approvals.
    const sw = [...host.querySelectorAll('[role="switch"]')]
    expect(sw).toHaveLength(1)
    expect(sw[0].getAttribute("aria-checked")).toBe("true")
    expect(text).toContain("Face ID to approve")
    expect(text).toContain("Asked for medium and high risk, or when the risk isn't known")
  })

  it("names the QA build, a session kept only for this launch, and a blocked microphone", async () => {
    await act(async () => root.render(<Settings {...base} profile="qa" persistence="this_launch_only" microphone={async () => "denied"} />))
    await flush()
    const text = host.textContent ?? ""
    expect(text).toContain("Gravitre QA")
    expect(text).toContain("Only until you close the app")
    expect(text).toContain("Turn it on in your phone's Settings to use Talk.")
    expect(host.querySelector(".set-ver")?.textContent).toBe("Gravitre QA 0.1.0")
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

describe("Settings: unlock and theme", () => {
  const props = (lock: Partial<{ on: boolean; onChange: (on: boolean) => Promise<string | null>; status: { available: boolean; kind: "face" | "none" } }>, onTheme = vi.fn()) => ({
    version: "0.1.0", profile: "production" as const, persistence: "secure" as const, openWeb: () => {}, onBack: () => {}, microphone: async () => "granted" as const,
    lock: { status: { available: true, kind: "face" as const }, on: true, onChange: async () => null, ...lock },
    theme: { choice: "system" as const, onChange: onTheme },
  })

  it("asks the app to change the switch and shows why it didn't", async () => {
    const onChange = vi.fn(async () => "Still on: the unlock was cancelled.")
    await act(async () => root.render(<Settings {...props({ onChange })} />))
    await act(async () => (host.querySelector('[role="switch"]') as HTMLButtonElement).click())
    expect(onChange).toHaveBeenCalledWith(false)
    expect(host.querySelector('[role="status"]')?.textContent).toBe("Still on: the unlock was cancelled.")
  })

  it("says when it's off, and when the phone has no lock to ask for", async () => {
    await act(async () => root.render(<Settings {...props({ on: false })} />))
    expect(host.textContent).toContain("Off. Approvals are sent without unlocking.")
    await act(async () => root.render(<Settings {...props({ status: { available: false, kind: "none" } })} />))
    expect(host.textContent).toContain("has no Face ID or passcode set up, so approvals that need it can't be sent.")
  })

  it("offers System, Light and Dark as one choice", async () => {
    const onTheme = vi.fn()
    await act(async () => root.render(<Settings {...props({}, onTheme)} />))
    const radios = [...host.querySelectorAll('[role="radiogroup"] [role="radio"]')]
    expect(radios.map((r) => [r.textContent, r.getAttribute("aria-checked")])).toEqual([["System", "true"], ["Light", "false"], ["Dark", "false"]])
    await act(async () => (radios[2] as HTMLButtonElement).click())
    expect(onTheme).toHaveBeenCalledWith("dark")
  })
})

describe("Settings on Android", () => {
  it("names Android Keystore and the theme", async () => {
    applyPlatform("android")
    try {
      await act(async () => root.render(<Settings version="0.1.0" profile="production" persistence="secure" lock={{ status: { available: true, kind: "fingerprint" }, on: true, onChange: async () => null }} theme={{ choice: "dark", onChange: () => {} }} openWeb={() => {}} onBack={() => {}} microphone={async () => "granted"} />))
      await flush()
      expect(host.textContent).toContain("Kept in Android Keystore")
      expect(host.textContent).toContain("Theme")
      expect(host.textContent).toContain("Always dark")
      expect(host.textContent).toContain("Screen lock to approve")
    } finally {
      applyPlatform("ios")
    }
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

  it("shows Core's counts beside Today and Agents, and nothing it didn't send", async () => {
    expect(countLabel("today", { waiting: 3, agents: 4 }, false)).toBe("3 waiting")
    expect(countLabel("today", { waiting: 0, agents: 4 }, false)).toBeNull()
    expect(countLabel("agents", { waiting: 3, agents: 4 }, false)).toBe("4")
    expect(countLabel("agents", { waiting: 3, agents: 1 }, true)).toBe("1 agent")
    expect(countLabel("agents", { waiting: null, agents: null }, true)).toBeNull()
    expect(countLabel("settings", { waiting: 3, agents: 4 }, false)).toBeNull()
    await act(async () => root.render(<AccountSheet me={null} workspace="Acme" role="admin" counts={{ waiting: 3, agents: null }} onSignOut={() => {}} onClose={() => {}} onOpen={() => {}} />))
    const values = [...document.querySelectorAll(".acct-links .srow-v")].map((v) => v.textContent)
    expect(values).toEqual(["3 waiting"])
    expect(document.body.textContent).toContain("Signs out this iPhone.")
  })
})
