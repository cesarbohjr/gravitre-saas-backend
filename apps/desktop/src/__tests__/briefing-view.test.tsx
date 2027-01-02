// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import sample from "@web/__tests__/briefing/sample.json"
import type { DesktopSession } from "../lib/session"
import { StoreProvider, useStore } from "../store"
import { Ask } from "../views/Ask"
import { Briefing } from "../views/Briefing"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const session: DesktopSession = { accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org_a", environment: "production", apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app" }
let role: string
let refuse: number | null
let sweep: Record<string, unknown>
let calls: { key: string; body: string }[]
let host: HTMLDivElement
let root: Root
const opened = vi.fn()
const played = vi.fn(async () => {})
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })
const flush = (ms = 0) => act(async () => { await new Promise((r) => setTimeout(r, ms)) })
const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.trim().startsWith(text)) as HTMLButtonElement | undefined
const press = async (text: string) => { await act(async () => button(text)!.click()); await flush(5) }

let store: ReturnType<typeof useStore>
function Shell() {
  store = useStore()
  return store.nav.view === "brief" ? <Briefing /> : store.nav.view === "ask" ? <Ask /> : null
}

beforeEach(async () => {
  role = "admin"; refuse = null; calls = []; opened.mockClear(); played.mockClear()
  sweep = { id: "s1", status: "partial", created_at: "2027-01-01T08:02:00Z" }
  Element.prototype.scrollTo = () => {}
  vi.stubGlobal("open", opened)
  vi.stubGlobal("Audio", class { play = played; pause() {} })
  URL.createObjectURL = () => "blob:x"; URL.revokeObjectURL = () => {}
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${(init?.method || "GET").toUpperCase()} ${new URL(url).pathname}`
    calls.push({ key, body: String(init?.body ?? "") })
    if (key === "GET /api/auth/me") return json({ user_id: "u", email: "a@example.com", org_id: "org_a", role, organizations: [{ id: "org_a", name: "Acme", role }] })
    if (key === "GET /api/intelligence/overview") return json({ briefing: sample, latest_sweep: sweep, readiness: { connector_count: 6 } })
    if (key === "POST /api/intelligence/overview/sweeps") {
      if (refuse) return json({ detail: "no" }, refuse)
      sweep = { id: "s2", status: "running", created_at: "2027-01-01T09:02:00Z" }
      return json({ sweep, started: true, message: "" })
    }
    if (key === "GET /api/voice/status") return json({ tts_enabled: true, stt_enabled: true })
    if (key === "POST /api/voice/tts") return new Response(new Blob(["x"]), { status: 200 })
    if (key === "POST /api/conversations") return json({ id: "c1", title: "Briefing" })
    if (key === "POST /api/assistant/chat") return json({ reply: "Start with the tickets." })
    if (key === "GET /api/approvals") return json({ approvals: [] })
    return json({})
  }))
  host = document.createElement("div"); document.body.append(host); root = createRoot(host)
})
afterEach(() => { act(() => root.unmount()); vi.unstubAllGlobals(); localStorage.clear(); document.body.innerHTML = "" })

async function open() {
  await act(async () => root.render(<StoreProvider session={session} onSession={() => {}}><Shell /></StoreProvider>))
  await flush()
  await act(async () => store.go({ view: "brief" }))
  await flush(5)
}

describe("the business briefing in the desktop app", () => {
  it("shows the briefing and opens the website for what changes something", async () => {
    await open()
    expect(host.textContent).toContain("4 things need your attention")
    await press("Make this a goal")
    await press("Sign in again")
    expect(opened.mock.calls.map((c) => c[0])).toEqual([
      "https://gravitre.app/intelligence/briefing?goal=zendesk%3Awaiting_tickets&ws=org_a&env=production",
      "https://gravitre.app/connectors/c-fresh?ws=org_a&env=production",
    ])
  })

  it("keeps the earlier briefing on screen while reading again, and can't be asked twice", async () => {
    await open()
    await press("Read again")
    expect(button("Reading…")?.disabled).toBe(true)
    expect(host.textContent).toContain("4 things need your attention")
    expect(calls.filter((c) => c.key.startsWith("POST")).map((c) => c.key)).toEqual(["POST /api/intelligence/overview/sweeps"])
  })

  it("says why it couldn't read again", async () => {
    refuse = 503
    await open()
    await press("Read again")
    expect(host.querySelector(".bz-bad")?.textContent).toBeTruthy()
    expect(button("Read again")?.disabled).toBe(false)
  })

  it("talks it through in a new conversation, aloud", async () => {
    await open()
    await press("Talk it through")
    await flush(20)
    const chats = calls.filter((c) => c.key === "POST /api/assistant/chat")
    expect(chats).toHaveLength(1)
    expect(chats[0].body).toContain("14 tickets open for over a week")
    expect(host.textContent).toContain("Start with the tickets.")
    expect(played).toHaveBeenCalledTimes(1)
  })

  it("tells a member who it is for, and shows none of it", async () => {
    role = "member"
    await open()
    expect(host.textContent).toContain("The business briefing is for owners and admins")
    expect(host.textContent).not.toContain("tickets open")
  })
})
