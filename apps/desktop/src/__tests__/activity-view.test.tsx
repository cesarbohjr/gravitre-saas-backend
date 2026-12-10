// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"
import type { ActivityEvent } from "../lib/api"
import { activityActor, activityApproval, activityResults, activityStatus, activitySystems, activityTitle } from "../lib/model"
import type { DesktopSession } from "../lib/session"

vi.mock("@tauri-apps/api/core", () => ({ invoke: async () => { throw new Error("no native shell in tests") } }))

import { StoreProvider, useStore } from "../store"
import { Activity } from "../views/Activity"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const sessionA: DesktopSession = {
  accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org_a", environment: "production",
  apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app",
}

function event(over: Partial<ActivityEvent>): ActivityEvent {
  return {
    id: "e", source: "agent", event_type: "run_completed", title: null, body: null, status: "completed",
    entity_type: null, entity_id: null, url: null, integration: null, metadata: null, created_at: new Date().toISOString(), ...over,
  }
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })

describe("desktop activity mapping (shared with the phone)", () => {
  it("maps title, systems, results, approval, status and actor exactly as the event reported", () => {
    const e = event({
      title: null, event_type: "invoice_sent", status: "rejected", integration: "stripe", body: "- One\n• Two\n\n",
      metadata: { integrations: ["hubspot", "stripe"], approval_status: "pending_review", agent_name: "Ledger" },
    })
    expect(activityTitle(e)).toBe("Invoice sent")
    expect(activitySystems(e)).toEqual(["stripe", "hubspot"])
    expect(activityResults(e)).toEqual(["One", "Two"])
    expect(activityResults(event({ metadata: { results: ["a", { b: 1 }] } }))).toEqual(["a", '{"b":1}'])
    expect(activityApproval(e)).toBe("Pending Review")
    expect(activityApproval(event({ metadata: { requires_approval: false } }))).toBe("Not needed")
    expect(activityApproval(event({}))).toBeNull()
    expect(activityStatus(e)).toEqual({ cls: "st-fail", label: "Rejected" })
    expect(activityActor(e)).toBe("Ledger")
    expect(activityActor(event({ source: "slack_bot" }))).toBe("Slack bot")
  })
})

describe("desktop Activity view", () => {
  let root: Root
  let host: HTMLDivElement
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); localStorage.clear() })

  const mount = async (fetchMock: (url: string, init?: RequestInit) => Promise<Response>) => {
    vi.stubGlobal("fetch", vi.fn(fetchMock))
    host = document.createElement("div")
    document.body.append(host)
    root = createRoot(host)
    let session = sessionA
    let store: ReturnType<typeof useStore> | null = null
    function Probe() { store = useStore(); return null }
    const render = () => root.render(
      <StoreProvider session={session} onSession={(next) => { if (next) { session = next; render() } }}>
        <Probe />
        <Activity />
      </StoreProvider>,
    )
    await act(async () => render())
    await act(async () => { await new Promise((r) => setTimeout(r, 20)) })
    return () => store!
  }
  const byText = (sel: string, text: string) => [...host.querySelectorAll(sel)].find((el) => el.textContent?.includes(text)) as HTMLElement | undefined

  it("filters by agent and by system, and shows the detail with a safe, scoped link", async () => {
    const opened = vi.fn()
    vi.stubGlobal("open", opened)
    await mount(async (url) => url.includes("/api/activity/recent")
      ? json({ events: [
          event({ id: "1", title: "Refund sent", integration: "stripe", url: "/runs/7", body: "Refunded $40", metadata: { agent_name: "Support" } }),
          event({ id: "2", title: "Lead synced", integration: "hubspot", url: "javascript:alert(1)", metadata: { agent_name: "Growth" } }),
        ] })
      : json({}))
    expect(byText("button", "Refund sent")).toBeTruthy()
    expect(byText("button", "Lead synced")).toBeTruthy()

    const agent = host.querySelector('select[aria-label="Agent"]') as HTMLSelectElement
    await act(async () => { agent.value = "Growth"; agent.dispatchEvent(new Event("change", { bubbles: true })) })
    expect(byText("button", "Refund sent")).toBeUndefined()
    expect(byText("button", "Lead synced")).toBeTruthy()
    await act(async () => { agent.value = ""; agent.dispatchEvent(new Event("change", { bubbles: true })) })

    const system = host.querySelector('select[aria-label="System"]') as HTMLSelectElement
    await act(async () => { system.value = "stripe"; system.dispatchEvent(new Event("change", { bubbles: true })) })
    expect(byText("button", "Lead synced")).toBeUndefined()
    await act(async () => byText("button", "Refund sent")!.click())
    const detail = host.querySelector('[role="dialog"][aria-label="Activity details"]')!
    expect(detail.textContent).toContain("Refunded $40")
    expect(detail.textContent).toContain("Support")

    await act(async () => { byText("button", "Open results on web")!.click(); await new Promise((r) => setTimeout(r, 0)) })
    expect(opened).toHaveBeenCalledWith("https://gravitre.app/runs/7?ws=org_a&env=production", "_blank", "noopener,noreferrer")

    // An unsafe link from Core is never opened.
    await act(async () => { system.value = ""; system.dispatchEvent(new Event("change", { bubbles: true })) })
    await act(async () => byText("button", "Lead synced")!.click())
    opened.mockClear()
    await act(async () => { byText("button", "Open results on web")!.click(); await new Promise((r) => setTimeout(r, 0)) })
    expect(opened).not.toHaveBeenCalled()
  })

  it("an activity answer or error for workspace A that lands after switching to B never shows in B", async () => {
    let releaseA!: () => void
    let failA!: () => void
    let calls = 0
    const store = await mount(async (url, init) => {
      const org = new Headers(init?.headers).get("x-org-id")
      if (!url.includes("/api/activity/recent")) return json({})
      if (org === "org_a") {
        calls += 1
        if (calls === 1) {
          await new Promise<void>((r) => (releaseA = r))
          return json({ events: [event({ id: "a1", title: "A's run" })] })
        }
        await new Promise<void>((r) => (failA = r))
        return new Response(JSON.stringify({ detail: "A is down" }), { status: 500 })
      }
      return json({ events: [event({ id: "b1", title: "B's run" })] })
    })
    // A second read for A is in flight too (it will fail late).
    await act(async () => { void store().refresh("activity") })
    await vi.waitFor(() => expect(typeof failA).toBe("function"))

    await act(async () => store().switchWorkspace("org_b"))
    await vi.waitFor(() => expect(store().activity.data.map((e) => e.id)).toEqual(["b1"]))

    await act(async () => { releaseA(); failA(); await new Promise((r) => setTimeout(r, 30)) })
    expect(store().activity.data.map((e) => e.id)).toEqual(["b1"])
    expect(store().activity.error).toBeNull()
    expect(host.textContent).not.toContain("A's run")
    expect(host.textContent).not.toContain("A is down")
  })

  it("Core's 503 (feed unavailable) shows as unavailable, never as an empty feed, and a later failure keeps the list but says so", async () => {
    let unavailable = true
    const store = await mount(async (url) => {
      if (!url.includes("/api/activity/recent")) return json({})
      if (unavailable) return new Response(JSON.stringify({ detail: "Activity feed unavailable" }), { status: 503, headers: { "content-type": "application/json" } })
      return json({ events: [event({ id: "1", title: "Refund sent" })] })
    })
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("Activity feed unavailable")
    expect(host.textContent).not.toContain("Nothing has run yet")
    expect(host.textContent).not.toContain("Loading…")

    unavailable = false
    await act(async () => byText("button", "Try again")!.click())
    await vi.waitFor(() => expect(byText("button", "Refund sent")).toBeTruthy())
    expect(host.querySelector('[role="alert"]')).toBeNull()

    unavailable = true
    await act(async () => { await store().refresh("activity") })
    expect(host.querySelector('[role="alert"]')?.textContent).toMatch(/Couldn't refresh activity \(Activity feed unavailable\)\. Showing what loaded at /)
    expect(byText("button", "Refund sent")).toBeTruthy()
  })
})
