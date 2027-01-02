// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import sample from "@web/__tests__/briefing/sample.json"
import { App } from "../App"
import { createSessionKeeper } from "../lib/session-keeper"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const session = { accessToken: "a", refreshToken: "r", expiresAt: null, orgId: "org-a", environment: "production", apiBase: "https://gravitre-saas-backend-production.up.railway.app", appBase: "https://gravitre.app" }
let host: HTMLDivElement
let root: Root
let role: string
let voice: boolean
let sweep: Record<string, unknown>
let calls: { key: string; body: Record<string, unknown> }[]
const openWeb = vi.fn((_url: string) => Promise.resolve(true))
const played = vi.fn(async () => {})

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })
const flush = (ms = 0) => act(async () => { await new Promise((r) => setTimeout(r, ms)) })
const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.trim().startsWith(text) || b.getAttribute("aria-label") === text) as HTMLButtonElement | undefined
const press = async (text: string) => { await act(async () => button(text)!.click()); await flush() }
const chats = () => calls.filter((c) => c.key === "POST /api/assistant/chat")

beforeEach(async () => {
  localStorage.clear()
  Element.prototype.scrollTo = () => {}
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true }
  role = "owner"; voice = true; calls = []; openWeb.mockClear(); played.mockClear()
  sweep = { id: "s1", status: "partial", created_at: "2027-01-01T08:02:00Z" }
  vi.stubGlobal("Audio", class { play = played; pause() {} })
  URL.createObjectURL = () => "blob:x"; URL.revokeObjectURL = () => {}
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${new URL(url).pathname}`
    calls.push({ key, body: typeof init?.body === "string" ? JSON.parse(init.body) : {} })
    if (key === "GET /api/auth/me") return json({ user_id: "u", email: "op@example.com", org_id: "org-a", organizations: [{ id: "org-a", name: "Acme", role }] })
    if (key === "GET /api/intelligence/overview") return json({ briefing: sample, latest_sweep: sweep, readiness: { connector_count: 6 } })
    if (key === "POST /api/intelligence/overview/sweeps") { sweep = { id: "s2", status: "queued", created_at: "2027-01-01T09:02:00Z" }; return json({ sweep, started: true, message: "" }) }
    if (key === "GET /api/voice/status") return json({ tts_enabled: voice, stt_enabled: voice })
    if (key === "POST /api/voice/tts") return new Response(new Blob(["x"]), { status: 200 })
    if (key === "POST /api/conversations") return json({ id: "c1", title: "Briefing" })
    if (key === "POST /api/assistant/chat") return json({ reply: "Start with the tickets." })
    if (key === "GET /api/approvals") return json({ approvals: [] })
    return json({})
  }))
  host = document.createElement("div"); document.body.append(host); root = createRoot(host)
})
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals() })

async function open() {
  const keeper = createSessionKeeper({ kind: "native", get: async (n: string) => (n === "session" ? JSON.stringify(session) : null), set: async () => {}, delete: async () => {} } as never)
  await act(async () => root.render(<App keeper={keeper} openWeb={openWeb} listenForLinks={() => () => {}} />))
  await flush()
  await press("Today")
}

describe("the business briefing on the phone", () => {
  it("opens from Today and sends people to the right place for each thing it offers", async () => {
    await open()
    await press("Business briefing")
    expect(host.querySelector("h1")?.textContent).toBe("Briefing")
    expect(host.textContent).toContain("4 things need your attention")
    await press("Make this a goal")
    await press("Sign in")
    expect(openWeb.mock.calls.map((c) => c[0])).toEqual([
      "https://gravitre.app/intelligence/briefing?goal=zendesk%3Awaiting_tickets&ws=org-a&env=production",
      "https://gravitre.app/connectors/c-fresh?ws=org-a&env=production",
    ])
    await press("Read again")
    expect(button("Reading…")?.disabled).toBe(true)
    expect(host.textContent).toContain("4 things need your attention")
    await press("Back to Today")
    expect(host.querySelector("h1")?.textContent).toBe("Today")
  })

  it("talks it through: asks once in a new conversation and reads the answer aloud", async () => {
    await open()
    await press("Business briefing")
    await press("Talk it through")
    await flush(20)
    expect(chats()).toHaveLength(1)
    expect(JSON.stringify(chats()[0].body)).toContain("14 tickets open for over a week")
    expect(chats()[0].body).toMatchObject({ conversation_id: "c1" })
    expect(host.textContent).toContain("Start with the tickets.")
    expect(played).toHaveBeenCalledTimes(1)
    // Leaving and coming back never asks it again.
    for (const way of ["Agents", "Settings"]) {
      await act(async () => (host.querySelector(".avatar-btn") as HTMLButtonElement).click())
      await press(way)
      await press("Back")
    }
    await press("Approvals")
    await press("Ask")
    await flush(20)
    expect(chats()).toHaveLength(1)
    expect(calls.filter((c) => c.key === "POST /api/conversations")).toHaveLength(1)
  })

  it("still answers in writing where Voice isn't available", async () => {
    voice = false
    await open()
    await press("Business briefing")
    await press("Talk it through")
    await flush(20)
    expect(host.textContent).toContain("Start with the tickets.")
    expect(calls.some((c) => c.key === "POST /api/voice/tts")).toBe(false)
  })

  it("isn't offered to a member, and nothing is asked for", async () => {
    role = "member"
    await open()
    expect(button("Business briefing")).toBeUndefined()
    expect(calls.some((c) => c.key.includes("intelligence"))).toBe(false)
  })
})
