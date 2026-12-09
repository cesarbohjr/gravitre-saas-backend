// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { StoreProvider, useStore } from "../store"
import { Ask } from "../views/Ask"
import { QuickAsk } from "../Overlays"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/**
 * Ask and Quick Ask send in two steps: start a conversation, then ask in it. Each request goes out
 * with the session current when it is sent. A message whose first step comes back after a
 * workspace switch or sign-out is unsent: it must stay unsent. A message already asked is sent:
 * it is neither cancelled nor asked again, and its answer never shows in the next workspace.
 */

const sessionA: DesktopSession = {
  accessToken: "t",
  refreshToken: "r",
  expiresAt: null,
  orgId: "org_a",
  environment: "production",
  apiBase: "https://api.gravitre.app",
  appBase: "https://gravitre.app",
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })

type Call = { path: string; method: string; org: string | null }
let calls: Call[]
let hold: Record<string, (() => void) | undefined>
let gate: Set<string>
let failChat: boolean

beforeEach(() => {
  calls = []
  hold = {}
  gate = new Set()
  failChat = false
  Element.prototype.scrollTo = () => {}
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = new URL(url).pathname
      const method = (init?.method || "GET").toUpperCase()
      const org = new Headers(init?.headers).get("x-org-id")
      calls.push({ path, method, org })
      const key = `${method} ${path}`
      if (gate.has(key)) await new Promise<void>((r) => (hold[key] = r))
      if (key === "POST /api/conversations") return json({ id: `conv_${org}`, title: "Renewal" })
      if (key === "POST /api/assistant/chat") {
        if (failChat) return new Response(JSON.stringify({ detail: "Assistant is busy" }), { status: 503, headers: { "content-type": "application/json" } })
        return json({ reply: `Answer from ${org}` })
      }
      if (path === "/api/conversations") return json({ conversations: [] })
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
  // As in the app: a switch goes home and closes overlays; sign-out removes the signed-in shell.
  return (
    <>
      {store.nav.view === "ask" ? <Ask /> : null}
      {store.overlay === "quick" ? <QuickAsk /> : null}
    </>
  )
}

async function mount(surface: "ask" | "quick") {
  const host = document.createElement("div")
  document.body.appendChild(host)
  const root: Root = createRoot(host)
  let session: DesktopSession | null = sessionA
  const render = () =>
    root.render(
      session ? (
        <StoreProvider
          session={session}
          onSession={(next) => {
            session = next
            render()
          }}
        >
          <Shell />
        </StoreProvider>
      ) : null,
    )
  await act(async () => render())
  await act(async () => (surface === "ask" ? store!.go("ask") : store!.setOverlay("quick")))
  return { host, root }
}

async function typeAndSend(host: HTMLElement, text: string) {
  const ta = host.querySelector<HTMLTextAreaElement>("textarea")!
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!
    setter.call(ta, text)
    ta.dispatchEvent(new Event("input", { bubbles: true }))
  })
  await act(async () => void ta.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })))
}

const settle = () => act(async () => void (await new Promise((r) => setTimeout(r, 30))))
const chats = () => calls.filter((c) => c.method === "POST" && c.path === "/api/assistant/chat")

for (const surface of ["ask", "quick"] as const) {
  const name = surface === "ask" ? "Ask" : "Quick Ask"
  describe(`${name} stops with the workspace it started in`, () => {
    it("control: a message in one workspace starts a conversation and is asked once", async () => {
      const { host, root } = await mount(surface)
      await typeAndSend(host, "Move the renewal to Friday")
      await vi.waitFor(() => expect(host.textContent).toContain("Answer from org_a"))
      expect(chats().map((c) => c.org)).toEqual(["org_a"])
      await act(async () => root.unmount())
    })

    it("unsent: the conversation comes back after a switch, so the message is not asked in B", async () => {
      gate.add("POST /api/conversations")
      const { host, root } = await mount(surface)
      await typeAndSend(host, "Move the renewal to Friday")
      await vi.waitFor(() => expect(hold["POST /api/conversations"]).toBeTypeOf("function"))
      await act(async () => store!.switchWorkspace("org_b"))
      await act(async () => hold["POST /api/conversations"]!())
      await settle()
      expect(chats()).toEqual([])
      await act(async () => root.unmount())
    })

    it("unsent: the conversation comes back after sign-out, so nothing is asked", async () => {
      gate.add("POST /api/conversations")
      const { host, root } = await mount(surface)
      await typeAndSend(host, "Move the renewal to Friday")
      await vi.waitFor(() => expect(hold["POST /api/conversations"]).toBeTypeOf("function"))
      await act(async () => store!.signOut())
      await act(async () => hold["POST /api/conversations"]!())
      await settle()
      expect(chats()).toEqual([])
      await act(async () => root.unmount())
    })

    it("sent: a question asked in A before the switch is asked once, not again, and its answer stays out of B", async () => {
      gate.add("POST /api/assistant/chat")
      const { host, root } = await mount(surface)
      await typeAndSend(host, "Move the renewal to Friday")
      await vi.waitFor(() => expect(hold["POST /api/assistant/chat"]).toBeTypeOf("function"))
      await act(async () => store!.switchWorkspace("org_b"))
      await act(async () => hold["POST /api/assistant/chat"]!())
      await settle()
      expect(chats().map((c) => c.org)).toEqual(["org_a"])
      expect(host.textContent).not.toContain("Answer from org_a")
      await act(async () => root.unmount())
    })

    it("a failed answer is announced, and is not asked again", async () => {
      failChat = true
      const { host, root } = await mount(surface)
      await typeAndSend(host, "Move the renewal to Friday")
      await vi.waitFor(() => expect(host.querySelector("[role='alert']")?.textContent).toContain("Assistant is busy"))
      await settle()
      expect(chats()).toHaveLength(1)
      await act(async () => root.unmount())
    })
  })
}

describe("Quick Ask status is announced", () => {
  it("the waiting line sits in a polite status region, and focus starts in the composer", async () => {
    gate.add("POST /api/assistant/chat")
    const { host, root } = await mount("quick")
    expect(document.activeElement).toBe(host.querySelector("textarea#qa"))
    await typeAndSend(host, "Move the renewal to Friday")
    await vi.waitFor(() => expect(hold["POST /api/assistant/chat"]).toBeTypeOf("function"))
    const status = host.querySelector("[role='status']")
    expect(status?.getAttribute("aria-live")).toBe("polite")
    expect(status?.textContent).toMatch(/\S/)
    await act(async () => hold["POST /api/assistant/chat"]!())
    await act(async () => root.unmount())
  })
})
