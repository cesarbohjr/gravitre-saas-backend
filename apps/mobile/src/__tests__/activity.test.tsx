// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ActivityEvent } from "@companion/api"
import { App } from "../App"
import { activityRows } from "../lib/activity"
import { createSessionKeeper } from "../lib/session-keeper"
import type { SecureStore } from "../lib/secure-store"
import { Activity, ACTIVITY_OFFLINE } from "../screens/Activity"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const APP = "https://gravitre.app"
const scope = { orgId: "org-a", environment: "production" }

function event(over: Partial<ActivityEvent>): ActivityEvent {
  return {
    id: "e", source: "agent", event_type: "run_completed", title: null, body: null, status: "completed",
    entity_type: null, entity_id: null, url: null, integration: null, metadata: null, created_at: "2026-12-09T10:00:00Z", ...over,
  }
}

describe("activity rows", () => {
  it("lists newest first in desktop's wording, and only what the event reported", () => {
    const rows = activityRows([
      event({ id: "old", title: "Synced contacts", created_at: "2026-12-08T09:00:00Z" }),
      event({ id: "new", title: null, event_type: "invoice_sent", status: "failed", body: "- Invoice 12\n- Invoice 13", metadata: { agent_name: "Ledger", approval_status: "approved" } }),
    ], APP, scope)
    expect(rows.map((r) => r.id)).toEqual(["new", "old"])
    expect(rows[0]).toMatchObject({ title: "Invoice sent", actor: "Ledger", status: "Failed", results: ["Invoice 12", "Invoice 13"], approval: "Approved" })
    expect(rows[1].results).toEqual([])
  })

  it("keeps only links desktop would open, and Gravitre links carry the workspace", () => {
    const links = activityRows([
      event({ id: "a", url: "/runs/42" }),
      event({ id: "b", url: "javascript:alert(1)" }),
      event({ id: "c", url: "http://example.com/x" }),
      event({ id: "d", url: "https://user:pw@gravitre.app/runs/1" }),
      event({ id: "e", url: "https://docs.example.com/page" }),
      event({ id: "f", url: "gravitre://auth?access_token=x" }),
    ], APP, scope).reduce<Record<string, string | null>>((m, r) => ({ ...m, [r.id]: r.link }), {})
    expect(links.a).toBe("https://gravitre.app/runs/42?ws=org-a&env=production")
    expect(links.b).toBeNull()
    expect(links.c).toBeNull()
    expect(links.d).toBeNull()
    expect(links.e).toBe("https://docs.example.com/page")
    expect(links.f).toBeNull()
  })
})

describe("Activity screen", () => {
  let host: HTMLDivElement
  let root: Root
  beforeEach(() => { host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals() })
  const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes(text) || b.getAttribute("aria-label") === text)

  it("shows the feed, opens a detail, and opens only a safe link", async () => {
    const openUrl = vi.fn()
    const api = { activity: vi.fn(async () => [
      event({ id: "a", title: "Refund approved", url: "/runs/7", body: "Refunded $40", metadata: { agent_name: "Support" } }),
      event({ id: "b", title: "Odd link", url: "javascript:alert(1)" }),
    ]) }
    await act(async () => root.render(<Activity api={api} appBase={APP} orgId="org-a" environment="production" stillCurrent={() => true} openUrl={openUrl} initiallyOnline />))
    await flush()
    expect(host.textContent).toContain("Refund approved")
    expect(host.textContent).toContain("Odd link")
    // Read-only: the list offers no decision.
    expect(button("Approve")).toBeUndefined()

    await act(async () => button("Refund approved")!.click())
    expect(host.textContent).toContain("Refunded $40")
    expect(host.textContent).toContain("Support")
    await act(async () => button("Open in your browser")!.click())
    expect(openUrl).toHaveBeenCalledWith("https://gravitre.app/runs/7?ws=org-a&env=production")

    await act(async () => button("Back to activity")!.click())
    await act(async () => button("Odd link")!.click())
    expect(button("Open in your browser")).toBeUndefined()
  })

  it("drops a feed that arrives after the workspace changed", async () => {
    let current = true
    let release: (v: ActivityEvent[]) => void = () => {}
    const api = { activity: vi.fn(() => new Promise<ActivityEvent[]>((r) => { release = r })) }
    await act(async () => root.render(<Activity api={api} appBase={APP} orgId="org-a" environment="production" stillCurrent={() => current} openUrl={() => {}} initiallyOnline />))
    current = false
    await act(async () => release([event({ id: "x", title: "Other workspace's run" })]))
    await flush()
    expect(host.textContent).not.toContain("Other workspace's run")
  })

  it("says what Core refused and reads again on request; says when offline", async () => {
    const api = { activity: vi.fn()
      .mockRejectedValueOnce(Object.assign(new Error("You don't have access to activity in this workspace."), { status: 403 }))
      .mockResolvedValueOnce([event({ id: "a", title: "Back again" })]) }
    await act(async () => root.render(<Activity api={api} appBase={APP} orgId="org-a" environment="production" stillCurrent={() => true} openUrl={() => {}} initiallyOnline={false} />))
    await flush()
    expect(host.querySelector("[role=alert]")?.textContent).toContain("You don't have access to activity in this workspace.")
    expect(host.textContent).toContain(ACTIVITY_OFFLINE)
    await act(async () => button("Try again")!.click())
    await flush()
    expect(api.activity).toHaveBeenCalledTimes(2)
    expect(host.textContent).toContain("Back again")
  })

  it("Core's 503 (feed unavailable) shows as unavailable, never as an empty feed; a later failure keeps the list but says so", async () => {
    let answer: () => Promise<ActivityEvent[]> = () => Promise.reject(Object.assign(new Error("Activity feed unavailable"), { status: 503 }))
    const down = answer
    const api = { activity: vi.fn(() => answer()) }
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true })
    const reread = async () => { await act(async () => document.dispatchEvent(new Event("visibilitychange"))); await flush() }
    const alert = () => host.querySelector("[role=alert] p")?.textContent ?? null
    await act(async () => root.render(<Activity api={api} appBase={APP} orgId="org-a" environment="production" stillCurrent={() => true} openUrl={() => {}} initiallyOnline />))
    await flush()
    expect(alert()).toBe("Activity feed unavailable")
    expect(host.textContent).not.toContain("Nothing has run yet")
    expect(host.textContent).not.toContain("Loading…")

    answer = async () => [event({ id: "a", title: "Refund sent" })]
    await reread()
    expect(alert()).toBeNull()
    answer = down
    await reread()
    expect(alert()).toBe("Couldn't refresh activity (Activity feed unavailable). Showing what loaded earlier.")
    expect(host.textContent).toContain("Refund sent")

    // An empty feed that then fails to refresh isn't presented as "nothing has run".
    answer = async () => []
    await reread()
    expect(host.textContent).toContain("Nothing has run yet")
    answer = down
    await reread()
    expect(host.textContent).not.toContain("Nothing has run yet")
    expect(alert()).toContain("Couldn't refresh activity")
  })
})

describe("Activity tab in the app", () => {
  let host: HTMLDivElement
  let root: Root
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals() })

  it("reads the signed-in workspace's feed, and a switch drops the old feed at once", async () => {
    host = document.createElement("div"); document.body.append(host); root = createRoot(host)
    const seen: Array<{ path: string; org: string | null }> = []
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      const path = new URL(url).pathname
      const org = new Headers(init.headers).get("x-org-id")
      seen.push({ path, org })
      if (path === "/api/auth/me") return Response.json({ organizations: [{ id: "org-a", name: "Acme" }, { id: "org-b", name: "Beta" }] })
      if (path === "/api/activity/recent") {
        if (org === "org-b") return new Promise<Response>(() => {})
        return Response.json({ events: [event({ id: "a", title: "Acme-only run" })] })
      }
      return Response.json({ approvals: [] })
    }))
    const values = new Map([["session", JSON.stringify({ accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org-a", environment: "production", apiBase: "https://api.gravitre.app", appBase: APP })]])
    const store: SecureStore = { kind: "native", async get(n) { return values.get(n) ?? null }, async set(n, v) { values.set(n, v) }, async delete(n) { values.delete(n) } }
    const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    await act(async () => root.render(<App keeper={createSessionKeeper(store)} openWeb={async () => true} listenForLinks={() => () => {}} />))
    await flush(); await flush()
    const tab = [...host.querySelectorAll("nav button")].find((b) => b.textContent === "Activity") as HTMLButtonElement
    await act(async () => tab.click())
    await flush()
    expect(host.textContent).toContain("Acme-only run")
    expect(seen.filter((s) => s.path === "/api/activity/recent").every((s) => s.org === "org-a")).toBe(true)

    const select = host.querySelector("#workspace-select") as HTMLSelectElement
    await act(async () => { select.value = "org-b"; select.dispatchEvent(new Event("change", { bubbles: true })) })
    await flush()
    expect(host.textContent).not.toContain("Acme-only run")
    expect(seen.some((s) => s.path === "/api/activity/recent" && s.org === "org-b")).toBe(true)
  })
})
