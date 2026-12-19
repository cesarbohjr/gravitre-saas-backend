// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { viewKey } from "../lib/view-key"
import { StoreProvider, useStore } from "../store"
import { Approvals } from "../views/Approvals"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const sessionA: DesktopSession = { accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org_a", environment: "production", apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app" }
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })
const row = (id: string, title: string) => ({ id, title, status: "pending", type: "workflow", created_at: new Date().toISOString() })

let store: ReturnType<typeof useStore> | null = null
/** The view, mounted the way the app shell mounts it. */
function Shell() {
  store = useStore()
  return (
    <div key={viewKey(store.nav.view, store.session)}>
      <Approvals />
    </div>
  )
}
afterEach(() => {
  vi.unstubAllGlobals()
  store = null
  localStorage.clear()
})

function setText(el: HTMLTextAreaElement, value: string) {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(el, value)
  el.dispatchEvent(new Event("input", { bubbles: true }))
}

async function mount() {
  const posts: Array<{ url: string; org: string | null; body: string }> = []
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const org = new Headers(init?.headers).get("x-org-id")
      if (init?.method === "POST") posts.push({ url, org, body: String(init.body ?? "") })
      if (url.endsWith("/api/auth/me")) return json({ user: { id: "u", email: "u@example.test" }, organizations: [{ id: "org_a", name: "Acme", role: "admin" }, { id: "org_b", name: "Beta", role: "admin" }] })
      if (url.endsWith("/api/approvals")) return json({ approvals: org === "org_b" ? [row("apr_b", "Refund 12 Beta invoices")] : [row("apr_a", "Close 40 Acme tickets")] })
      return json({})
    }),
  )
  const host = document.createElement("div")
  document.body.append(host)
  const root = createRoot(host)
  let session = sessionA
  const render = () =>
    root.render(
      <StoreProvider session={session} onSession={(next) => { if (next) { session = next; act(() => render()) } }}>
        <Shell />
      </StoreProvider>,
    )
  await act(async () => render())
  await act(async () => store!.go({ view: "appr" }))
  await vi.waitFor(() => expect(host.textContent).toContain("Close 40 Acme tickets"))
  const openReject = [...host.querySelectorAll("button")].find((b) => b.textContent?.startsWith("Reject"))!
  await act(async () => openReject.click())
  const field = host.querySelector<HTMLTextAreaElement>("#rej")!
  await act(async () => setText(field, "Wrong queue for Acme"))
  expect(host.querySelector<HTMLTextAreaElement>("#rej")!.value).toBe("Wrong queue for Acme")
  return { host, root, posts }
}

describe("Approvals: a rejection being written does not follow the person to another workspace", () => {
  it("a link that opens Approvals in workspace B closes the form and drops the reason written in A", async () => {
    const { host, root, posts } = await mount()
    await act(async () => store!.switchWorkspace("org_b", { view: "appr" }))
    await vi.waitFor(() => expect(host.textContent).toContain("Refund 12 Beta invoices"))
    expect(host.textContent).not.toContain("Close 40 Acme tickets")
    expect(host.querySelector("#rej"), "the rejection form stayed open on workspace B's approval").toBeNull()
    const openReject = [...host.querySelectorAll("button")].find((b) => b.textContent?.startsWith("Reject"))!
    await act(async () => openReject.click())
    expect(host.querySelector<HTMLTextAreaElement>("#rej")!.value, "workspace A's reason was kept").toBe("")
    expect(posts).toEqual([])
    await act(async () => root.unmount())
    host.remove()
  })

  it("a link to a specific approval in workspace B does the same", async () => {
    const { host, root, posts } = await mount()
    await act(async () => store!.switchWorkspace("org_b", { view: "appr", select: "apr_b" }))
    await vi.waitFor(() => expect(host.textContent).toContain("Refund 12 Beta invoices"))
    expect(host.querySelector("#rej")).toBeNull()
    expect(posts).toEqual([])
    await act(async () => root.unmount())
    host.remove()
  })
})
