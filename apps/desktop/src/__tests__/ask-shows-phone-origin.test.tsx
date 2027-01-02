// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { StoreProvider, useStore } from "../store"
import { Ask } from "../views/Ask"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/** Core records "mobile" for conversations started on the phone (5a254420d). Desktop names that origin "Phone". */

const session: DesktopSession = {
  accessToken: "t",
  refreshToken: "r",
  expiresAt: null,
  orgId: "org_a",
  environment: "production",
  apiBase: "https://api.gravitre.app",
  appBase: "https://gravitre.app",
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })
const now = new Date().toISOString()

beforeEach(() => {
  Element.prototype.scrollTo = () => {}
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const path = new URL(url).pathname
      if (path === "/api/conversations")
        return json({ conversations: [{ id: "p1", title: "From the phone", preview: "Hi", surface: "mobile", created_at: now, updated_at: now, message_count: 2 }] })
      if (path === "/api/conversations/p1/messages") return json({ messages: [] })
      if (path === "/api/agents") return json({ agents: [] })
      if (path === "/api/approvals") return json({ approvals: [] })
      return json({})
    }),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
  document.body.innerHTML = ""
})

let store: ReturnType<typeof useStore> | null = null
function Shell() {
  store = useStore()
  return store.nav.view === "ask" ? <Ask /> : null
}

it("labels a conversation started on a phone as Phone, and says so when it is open", async () => {
  const host = document.createElement("div")
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () =>
    root.render(
      <StoreProvider session={session} onSession={() => {}}>
        <Shell />
      </StoreProvider>,
    ),
  )
  await act(async () => store!.go("ask"))
  await act(async () => void (await new Promise((r) => setTimeout(r, 30))))
  const row = [...host.querySelectorAll<HTMLButtonElement>("button.row")].find((b) => b.textContent?.includes("From the phone"))
  expect(row?.querySelector("[role='img'][aria-label='Phone']")).not.toBeNull()
  await act(async () => row!.click())
  await act(async () => void (await new Promise((r) => setTimeout(r, 30))))
  await act(async () => host.querySelector<HTMLButtonElement>("button[aria-label='More']")!.click())
  expect(host.querySelector("[role='menu']")?.textContent).toContain("Started on a phone")
  await act(async () => root.unmount())
})

it("the empty list names the phone among the places conversations come from", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => (new URL(url).pathname === "/api/conversations" ? json({ conversations: [] }) : json({}))))
  const host = document.createElement("div")
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () =>
    root.render(
      <StoreProvider session={session} onSession={() => {}}>
        <Shell />
      </StoreProvider>,
    ),
  )
  await act(async () => store!.go("ask"))
  await act(async () => void (await new Promise((r) => setTimeout(r, 30))))
  expect(host.textContent).toContain("Your conversations from the web, desktop, extension and phone show up here.")
  await act(async () => root.unmount())
})
