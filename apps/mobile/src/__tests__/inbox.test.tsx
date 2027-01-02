// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { App } from "../App"
import { createSessionKeeper } from "../lib/session-keeper"
import type { SecureStore } from "../lib/secure-store"
import { switchWorkspaceTo } from "./helpers/switch-workspace"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const session = { accessToken: "access", refreshToken: "refresh", expiresAt: null, orgId: "org-a", environment: "production", apiBase: "https://gravitre-saas-backend-production.up.railway.app", appBase: "https://gravitre.app" }
const me = { user_id: "u-1", email: "op@example.com", org_id: "org-a", organizations: [{ id: "org-a", name: "Acme", role: "admin" }, { id: "org-b", name: "Beta", role: "member" }] }
const store = (): SecureStore => {
  const values = new Map([["session", JSON.stringify(session)]])
  return { kind: "native", async get(n) { return values.get(n) ?? null }, async set(n, v) { values.set(n, v) }, async delete(n) { values.delete(n) } }
}
const row = (id: string, title: string, url: string, more = {}) => ({ id, type: "system", title, body: "", url, is_read: false, created_at: new Date().toISOString(), ...more })

let root: Root
let host: HTMLDivElement
let rows: Record<string, ReturnType<typeof row>[]>
let posts: string[]
const openWeb = vi.fn(async () => true)
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes(text)) as HTMLButtonElement
const press = async (text: string) => { await act(async () => button(text).click()); await flush() }
const openInbox = async () => { await press("Account"); await press("Notifications") }

beforeEach(async () => {
  localStorage.clear()
  openWeb.mockClear()
  posts = []
  rows = { "org-a": [row("n1", "Your business briefing is ready", "/intelligence/briefing"), row("n2", "Approval needed: Refund", "/approvals?id=run-9"), row("n3", "Goal behind pace", "/goals/g-1")], "org-b": [] }
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
    const path = new URL(url).pathname
    const org = new Headers(init.headers).get("x-org-id")!
    if (init.method === "POST") {
      posts.push(path)
      rows[org] = rows[org].map((r) => (path.endsWith("read-all") || path.includes(`/${r.id}/`) ? { ...r, is_read: true } : r))
      return Response.json({ ok: true })
    }
    if (path === "/api/auth/me") return Response.json(me)
    if (path === "/api/approvals") return Response.json({ approvals: [] })
    if (path === "/api/notifications") return Response.json({ notifications: rows[org], unread_count: rows[org].filter((r) => !r.is_read).length })
    return Response.json({})
  }))
  host = document.createElement("div")
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root.render(<App keeper={createSessionKeeper(store())} openWeb={openWeb} listenForLinks={() => () => {}} />))
  await flush()
  await flush()
})
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals() })

describe("phone notifications", () => {
  it("marks the account button, lists the shared notifications and reads one everywhere", async () => {
    expect(host.querySelector(".avatar-btn")!.textContent).toContain("Account, 3 new")
    await openInbox()
    expect(host.querySelector("h1")!.textContent).toBe("Notifications")
    expect(host.querySelectorAll(".in-dot.on")).toHaveLength(3)
    await press("Goal behind pace")
    expect(posts).toEqual(["/api/notifications/n3/read"])
    expect(openWeb).toHaveBeenCalledWith(expect.stringMatching(/^https:\/\/gravitre\.app\/goals\/g-1\?ws=org-a/))
    expect(host.querySelector(".avatar-btn")!.textContent).toContain("2 new")
  })

  it("opens the briefing and approvals in the app, and decides nothing", async () => {
    await openInbox()
    await press("Your business briefing is ready")
    expect(host.querySelector("h1")!.textContent).toBe("Briefing")
    await openInbox()
    await press("Approval needed: Refund")
    expect(host.querySelector("h1")!.textContent).toBe("Approvals")
    expect(posts.filter((p) => !p.startsWith("/api/notifications/"))).toEqual([])
    expect(openWeb).not.toHaveBeenCalled()
  })

  it("marks all as read, and another workspace shows none of them", async () => {
    await openInbox()
    await press("Mark all as read")
    expect(posts).toEqual(["/api/notifications/read-all"])
    expect(host.querySelector(".avatar-dot")).toBeNull()
    await switchWorkspaceTo(host, "org-b")
    await flush()
    await openInbox()
    expect(host.textContent).toContain("You're up to date")
    expect(host.textContent).not.toContain("Goal behind pace")
  })
})
