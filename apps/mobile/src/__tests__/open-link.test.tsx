// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { App } from "../App"
import { createSessionKeeper } from "../lib/session-keeper"
import type { SecureStore } from "../lib/secure-store"
import { decidePhoneOpenLink, LINK_APPROVAL_GONE, LINK_ASSIGNMENT_GONE, parsePhoneOpenLink } from "../lib/open-link"
import { PRODUCTION_PROFILE } from "../lib/profile"
import { signOutButton } from "./helpers/switch-workspace"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const QA = { scheme: "gravitre-qa" }
const link = (q: Record<string, string>, scheme = "gravitre") => `${scheme}://open?${new URLSearchParams(q)}`

describe("phone links into an approval or assignment: format", () => {
  it("reads the desktop's gravitre://open format for an approval or an assignment, with an item id", () => {
    expect(parsePhoneOpenLink(link({ view: "appr", select: "ap-1", org: "org-a" }), PRODUCTION_PROFILE)?.target).toEqual({ tab: "approvals", select: "ap-1" })
    expect(parsePhoneOpenLink(link({ view: "assign", select: "job-7" }), PRODUCTION_PROFILE)?.target).toEqual({ tab: "assignments", select: "job-7" })
    expect(parsePhoneOpenLink(link({ view: "appr", select: "ap-1" }, "gravitre-qa"), QA)?.target.select).toBe("ap-1")
  })

  it("refuses anything else: no item, another view, another build's scheme, the web, a bad id, a sign-in link", () => {
    for (const [url, profile] of [
      [link({ view: "appr" }), PRODUCTION_PROFILE],
      [link({ view: "act", select: "x" }), PRODUCTION_PROFILE],
      [link({ view: "ask", select: "c1" }), PRODUCTION_PROFILE],
      [link({ view: "appr", select: "ap-1" }, "gravitre-qa"), PRODUCTION_PROFILE],
      [link({ view: "appr", select: "ap-1" }), QA],
      ["https://gravitre.app/approvals?id=ap-1", PRODUCTION_PROFILE],
      [link({ view: "appr", select: "ap 1;<x>" }), PRODUCTION_PROFILE],
      [link({ view: "appr", select: "ap-1", org: "../org" }), PRODUCTION_PROFILE],
      ["gravitre://auth?handoff_id=x&code=y", PRODUCTION_PROFILE],
    ] as const) expect(parsePhoneOpenLink(url, profile)).toBeNull()
  })

  it("opens in this workspace, asks before another one the person is in, waits for the list, refuses the rest", () => {
    const open = parsePhoneOpenLink(link({ view: "appr", select: "ap-1", org: "org-b" }), PRODUCTION_PROFILE)!
    const orgs = [{ id: "org-a", name: "Acme" }, { id: "org-b", name: "Beta" }]
    expect(decidePhoneOpenLink(open, "org-b", orgs).kind).toBe("go")
    expect(decidePhoneOpenLink(open, "org-a", orgs)).toMatchObject({ kind: "confirm-switch", orgId: "org-b", name: "Beta" })
    expect(decidePhoneOpenLink(open, "org-a", null).kind).toBe("wait")
    expect(decidePhoneOpenLink(open, "org-a", [orgs[0]]).kind).toBe("refuse")
  })
})

const session = {
  accessToken: "access", refreshToken: "refresh", expiresAt: null,
  orgId: "org-a", environment: "production", apiBase: "https://gravitre-saas-backend-production.up.railway.app", appBase: "https://gravitre.app",
}
let me = {
  user_id: "u-1", email: "op@example.com", org_id: "org-a",
  organizations: [{ id: "org-a", name: "Acme", role: "admin" }, { id: "org-b", name: "Beta Client", role: "admin" }],
}
const ME_A = { ...me }
const job = (id: string, title: string) => ({ jobId: id, kind: "agent_run", status: "awaiting_approval", result: { action_title: title }, error: null, createdAt: "2026-12-09T10:00:00Z", finishedAt: null })

function nativeStore(initial?: object): SecureStore {
  const values = new Map<string, string>(initial ? [["session", JSON.stringify(initial)]] : [])
  return { kind: "native", async get(n) { return values.get(n) ?? null }, async set(n, v) { values.set(n, v) }, async delete(n) { values.delete(n) } }
}

describe("phone links into an approval or assignment: in the app", () => {
  let host: HTMLDivElement
  let root: Root
  let seen: Array<{ method: string; path: string; org: string | null }>
  let deliver: (url: string) => void
  beforeEach(() => {
    host = document.createElement("div")
    document.body.append(host)
    root = createRoot(host)
    seen = []
    me = { ...ME_A }
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = new URL(url)
      const org = new Headers(init.headers).get("x-org-id")
      seen.push({ method: init.method ?? "GET", path: u.pathname, org })
      if (u.pathname === "/api/auth/me") return Response.json(me)
      if (u.pathname === "/api/approvals" && !u.search) {
        return Response.json({ approvals: org === "org-b" ? [{ id: "ap-b", title: "Beta refund", status: "pending" }] : [{ id: "ap-a", title: "Acme refund", status: "pending" }, { id: "ap-a2", title: "Acme credit", status: "pending" }] })
      }
      if (u.pathname === "/api/agent-jobs") return Response.json({ jobs: [job("job-7", "Send the renewal quote"), job("job-8", "Chase invoices")] })
      return Response.json({ approvals: [] })
    }))
  })
  afterEach(() => {
    act(() => root.unmount())
    host.remove()
    vi.unstubAllGlobals()
  })
  const flush = () => act(async () => { for (let i = 0; i < 4; i++) await new Promise((r) => setTimeout(r, 0)) })
  const start = async (keeper = createSessionKeeper(nativeStore(session))) => {
    await act(async () => root.render(<App keeper={keeper} openWeb={async () => true} listenForLinks={(h) => { deliver = h; return () => {} }} />))
    await flush(); await flush()
    return keeper
  }
  const open = async (url: string) => { await act(async () => deliver(url)); await flush(); await flush() }
  const heading = (id: string) => host.querySelector(`#${id}`)?.textContent ?? null
  const writes = () => seen.filter((s) => s.method !== "GET")

  it("an approval link opens that approval's detail in this workspace and decides nothing", async () => {
    await start()
    await open(link({ view: "appr", select: "ap-a2", org: "org-a" }))
    expect(heading("approval-heading")).toContain("Acme credit")
    expect(host.querySelector('[aria-label="Back to approvals"]')).not.toBeNull()
    expect(writes()).toEqual([])
  })

  it("an assignment link opens that assignment from another tab, and decides nothing", async () => {
    await start()
    await act(async () => ([...host.querySelectorAll("nav button")].find((b) => b.textContent?.includes("Ask")) as HTMLButtonElement).click())
    await flush()
    await open(link({ view: "assign", select: "job-8" }))
    expect(heading("assignment-heading")).toBe("Chase invoices")
    expect(host.querySelector('nav button[aria-current="page"]')?.textContent).toContain("Assignments")
    expect(writes()).toEqual([])
  })

  it("an item that isn't in Core's list says so and opens nothing in its place", async () => {
    await start()
    await open(link({ view: "appr", select: "ap-gone" }))
    expect(host.textContent).toContain(LINK_APPROVAL_GONE)
    expect(host.querySelector("#approval-heading")).toBeNull()
    await open(link({ view: "assign", select: "job-gone" }))
    expect(host.textContent).toContain(LINK_ASSIGNMENT_GONE)
    expect(host.querySelector("#assignment-heading")).toBeNull()
  })

  it("a link for another workspace asks first: Stay here changes nothing, Switch moves there and opens the item", async () => {
    const keeper = await start()
    await open(link({ view: "appr", select: "ap-b", org: "org-b" }))
    const dialog = host.querySelector('[role="alertdialog"]')!
    expect(dialog.textContent).toContain("Beta Client")
    expect(document.activeElement?.textContent).toBe("Switch to Beta Client")
    expect(keeper.get()!.orgId).toBe("org-a")
    expect(seen.some((s) => s.org === "org-b")).toBe(false)

    await act(async () => ([...dialog.querySelectorAll("button")].find((b) => b.textContent === "Stay here") as HTMLButtonElement).click())
    await flush()
    expect(host.querySelector('[role="alertdialog"]')).toBeNull()
    expect(keeper.get()!.orgId).toBe("org-a")
    expect(seen.some((s) => s.org === "org-b")).toBe(false)
    expect(host.querySelector("#approval-heading")).toBeNull()

    await open(link({ view: "appr", select: "ap-b", org: "org-b" }))
    await act(async () => (host.querySelector('[role="alertdialog"] button') as HTMLButtonElement).click())
    await flush(); await flush()
    expect(keeper.get()!.orgId).toBe("org-b")
    expect(host.textContent).toContain("Now in Beta Client.")
    expect(heading("approval-heading")).toContain("Beta refund")
    expect(writes()).toEqual([])
  })

  it("a link for a workspace the person isn't in is refused and nothing moves", async () => {
    const keeper = await start()
    await open(link({ view: "appr", select: "ap-x", org: "org-z" }))
    expect(host.textContent).toContain("aren't in on this phone, so nothing was opened")
    expect(host.querySelector('[role="alertdialog"]')).toBeNull()
    expect(keeper.get()!.orgId).toBe("org-a")
    expect(seen.some((s) => s.org === "org-z")).toBe(false)
  })

  it("a link that arrives signed out waits for sign-in, then opens; signing out drops a waiting link", async () => {
    const keeper = await start(createSessionKeeper(nativeStore()))
    await open(link({ view: "appr", select: "ap-a" }))
    expect(host.querySelector("#approval-heading")).toBeNull()
    expect(seen.filter((s) => s.path.startsWith("/api/approvals"))).toEqual([])
    await act(async () => { await keeper.save(session) })
    await flush(); await flush()
    expect(heading("approval-heading")).toContain("Acme refund")

    // A link for another workspace is waiting on the question; signing out drops it.
    await open(link({ view: "appr", select: "ap-b", org: "org-b" }))
    expect(host.querySelector('[role="alertdialog"]')).not.toBeNull()
    const out = await signOutButton(host)
    await act(async () => out.click())
    await flush()
    await act(async () => { await keeper.save(session) })
    await flush(); await flush()
    expect(host.querySelector('[role="alertdialog"]')).toBeNull()
    expect(keeper.get()!.orgId).toBe("org-a")
  })

  // Core ending the session (a refused refresh or a 401) is not a sign-out: the person who held it
  // can sign back in and still reach the item a link pointed at. Nobody else inherits that link.
  it("a link held after Core ends the session opens when the same person signs back in", async () => {
    const keeper = await start()
    await act(async () => keeper.set(null))
    await flush()
    await open(link({ view: "appr", select: "ap-a2", org: "org-a" }))
    expect(host.querySelector("#approval-heading")).toBeNull()
    await act(async () => { await keeper.save(session) })
    await flush(); await flush()
    expect(heading("approval-heading")).toContain("Acme credit")
    expect(writes()).toEqual([])
  })

  it("a link held after Core ends the session is dropped when a different account signs in", async () => {
    const keeper = await start()
    await act(async () => keeper.set(null))
    await flush()
    await open(link({ view: "appr", select: "ap-a2", org: "org-a" }))
    await open(link({ view: "appr", select: "ap-b", org: "org-b" }))
    // Someone else signs in on this phone, with access to both workspaces the links named.
    me = { ...ME_A, user_id: "u-2", email: "other@example.com" }
    await act(async () => { await keeper.save(session) })
    await flush(); await flush()
    expect(host.querySelector("#approval-heading")).toBeNull()
    expect(host.querySelector('[role="alertdialog"]')).toBeNull()
    expect(keeper.get()!.orgId).toBe("org-a")
    expect(seen.some((s) => s.org === "org-b")).toBe(false)
    expect(writes()).toEqual([])
    // That account's own links still open as usual.
    await open(link({ view: "appr", select: "ap-a2", org: "org-a" }))
    expect(heading("approval-heading")).toContain("Acme credit")
  })
})
