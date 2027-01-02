// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import type { InboxRow } from "../lib/inbox"

vi.mock("@tauri-apps/api/core", () => ({ invoke: async () => { throw new Error("no native shell in tests") } }))

import { StoreProvider, useStore } from "../store"
import { Inbox } from "../views/Inbox"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const sessionA: DesktopSession = { accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org_a", environment: "production", apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app" }
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })
const row = (id: string, more: Partial<InboxRow> = {}): InboxRow => ({ id, type: "system", title: "Your business briefing is ready", body: "4 things stood out.", url: "/intelligence/briefing", is_read: false, created_at: new Date(Date.now() + ++tick).toISOString(), ...more })

let root: Root
let host: HTMLDivElement
let store: ReturnType<typeof useStore>
let rows: Record<string, InboxRow[]>
let posts: string[]
let fail = false
let tick = 0

function Grab() {
  store = useStore()
  return null
}

beforeEach(async () => {
  rows = { org_a: [row("n1")], org_b: [] }
  posts = []
  fail = false
  vi.spyOn(document, "hasFocus").mockReturnValue(true)
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const org = new Headers(init?.headers).get("x-org-id")!
    const path = new URL(url).pathname
    if (init?.method === "POST" && path.startsWith("/api/notifications/")) {
      posts.push(path)
      const id = path.split("/")[3]
      rows[org] = rows[org].map((r) => (id === "read-all" || r.id === id ? { ...r, is_read: true } : r))
      return json({ ok: true })
    }
    if (path === "/api/notifications") return fail ? json({ detail: "down" }, 500) : json({ notifications: rows[org], unread_count: rows[org].filter((r) => !r.is_read).length })
    return json({})
  }))
  host = document.createElement("div")
  document.body.append(host)
  root = createRoot(host)
  let session = sessionA
  const render = () => root.render(<StoreProvider session={session} onSession={(next) => { if (next) session = next; render() }}><Grab /><Inbox /></StoreProvider>)
  await act(async () => render())
  await vi.waitFor(() => expect(store.inbox.at).not.toBeNull())
})
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); vi.restoreAllMocks(); localStorage.clear() })

const again = () => act(async () => store.refresh("inbox"))
const item = () => host.querySelector("button.rwb") as HTMLButtonElement

describe("desktop notifications", () => {
  it("opening one marks it read for every device and goes where it leads", async () => {
    expect(store.inbox.data.unread).toBe(1)
    await act(async () => item().click())
    expect(posts).toEqual(["/api/notifications/n1/read"])
    expect(store.nav.view).toBe("brief")
    expect(store.inbox.data.unread).toBe(0)
    expect(host.querySelector('[aria-label="Unread"]')).toBeNull()
  })

  it("marks all as read", async () => {
    await act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent === "Mark all as read")!.click())
    expect(posts).toEqual(["/api/notifications/read-all"])
    expect(host.textContent).not.toContain("Mark all as read")
  })

  it("says only what is new, once, and leaves approvals and assignments to their own notices", async () => {
    expect(store.notices).toEqual([]) // What was there at the start isn't news.
    rows.org_a = [row("n2", { title: "Sales are down", url: "/goals/g-1" }), row("n3", { type: "approval_needed", title: "Approval needed" }), row("n4", { type: "run_failed", entity_type: "workflow_run", entity_id: "run-1", title: "Operator task failed", url: "/assignments/job-1" }), row("n8", { type: "run_started", title: "Agent started" }), ...rows.org_a]
    await again()
    await again()
    expect(store.notices.map((n) => [n.title, n.open.view])).toEqual([["Sales are down", "inbox"]])
  })

  it("an older one that moves into the list isn't news", async () => {
    rows.org_a = [...rows.org_a, row("old", { title: "Older", created_at: "2026-01-01T00:00:00Z" })]
    await again()
    rows.org_a = [row("older", { title: "Older still", created_at: "2025-12-01T00:00:00Z" })] // All the known ones were archived.
    await again()
    expect(store.notices).toEqual([])
  })

  it("other news can be turned off and keeps quiet hours; a failed run doesn't", async () => {
    await act(async () => store.setPrefs({ notifyNews: false }))
    rows.org_a = [row("n5"), ...rows.org_a]
    await again()
    await act(async () => store.setPrefs({ notifyNews: true, pausedUntil: Date.now() + 60_000 }))
    rows.org_a = [row("n6"), ...rows.org_a]
    await again()
    expect(store.notices).toEqual([])
    rows.org_a = [row("n7", { type: "run_failed", title: "Run failed: Weekly report", url: "/runs/r-1" }), ...rows.org_a]
    await again()
    expect(store.notices.map((n) => n.title)).toEqual(["Run failed: Weekly report"])
    await act(async () => store.setPrefs({ notifyNews: false }))
    rows.org_a = [row("n9", { type: "scheduled_run_failed", title: "The schedule for Weekly report was turned off", url: "/schedules" }), ...rows.org_a]
    await again()
    expect(store.notices.map((n) => n.title)).toContain("The schedule for Weekly report was turned off")
  })

  it("keeps the last list when a refresh fails, and says so", async () => {
    fail = true
    await again()
    expect(host.textContent).toContain("Couldn't refresh notifications")
    expect(host.textContent).toContain("Your business briefing is ready")
  })

  it("another workspace's notifications never show after a switch", async () => {
    await act(async () => store.switchWorkspace("org_b"))
    await vi.waitFor(() => expect(host.textContent).toContain("You're up to date"))
    expect(host.textContent).not.toContain("Your business briefing is ready")
    expect(store.notices).toEqual([])
  })
})
