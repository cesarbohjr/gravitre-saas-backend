// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, expect, it, vi } from "vitest"
import { QuickAsk } from "../Overlays"
import { Ask } from "../views/Ask"
import { StoreProvider, useStore } from "../store"
import type { DesktopSession } from "../lib/session"

/** Everything Chat could do before its redesign, still here and still working. */

let store: ReturnType<typeof useStore> | null = null
function Chat() {
  store = useStore()
  return store.nav.view === "ask" ? <Ask /> : null
}
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
Element.prototype.scrollTo = () => {}

const session: DesktopSession = { accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org-1", environment: "production", apiBase: "https://core.test", appBase: "https://app.test" }
const json = (data: unknown) => new Response(JSON.stringify(data), { status: 200, headers: { "content-type": "application/json" } })
const now = new Date().toISOString()
const ev = (o: unknown) => `data: ${JSON.stringify(o)}\n\n`
const ANSWER = [
  ev({ type: "tool-input-available", toolCallId: "1", toolName: "searchKnowledgeBase", input: {} }),
  ev({ type: "tool-output-available", toolCallId: "1", output: { results: [{}] } }),
  ev({ type: "text-delta", id: "t", delta: "Breaches are down **14%**." }),
  ev({ type: "data-intelligence", data: { messageId: "answer-1", contextSources: { used: [{ name: "SLA tickets", kind: "Zendesk", texts: ["41 tickets passed their SLA."] }, { name: "Support team", kind: "Memory" }], skipped: [{ reason: "not_connected", label: "HubSpot", count: 2 }], summary: null } } }),
  ev({ type: "data-suggestions", data: { suggestions: ["What's driving it?"] } }),
].join("")
/** Chat's default path: no record of sources, only what its searches found. */
const SEARCHED = [
  ev({ type: "tool-input-available", toolCallId: "1", toolName: "searchKnowledgeBase", input: {} }),
  ev({ type: "tool-output-available", toolCallId: "1", output: { results: [{ title: "Refund policy", sourceId: "s1", passageId: "p1", snippet: "Refunds" }, { title: "Price list", url: "https://example.com/prices", snippet: "Pro is $40." }] } }),
  ev({ type: "text-delta", id: "t", delta: "Within 30 days." }),
  ev({ type: "data-intelligence", data: { messageId: "answer-2" } }),
].join("")
/** Turned down before it began. */
const BUSY = "busy"
const FAILED = ev({ type: "error", errorText: "HubSpot stopped responding." })

const request = (extra: object = {}) => ({
  id: "apr-1", title: "SLA Rescue", status: "pending", type: "workflow", created_at: now, gate_type: "execute", requested_by_name: "Maya Torres", viewer_can_approve: true,
  context: { conversation_id: "c1" },
  steps: [{ text: "Set the ticket status", access: "write", app: "freshservice", action: "freshservice.tickets.update_status", arguments: { ticket_id: 4242, status: 3 } }],
  ...extra,
})

let root: Root | null = null
let calls: { path: string; method: string; body: Record<string, unknown> }[] = []
let replies: string[] = []
const tick = (ms = 30) => act(async () => void (await new Promise((r) => setTimeout(r, ms))))

async function open(opts: { approvals?: unknown[]; role?: string; replies?: string[]; quick?: boolean } = {}) {
  calls = []
  replies = opts.replies ?? [ANSWER]
  vi.stubGlobal("open", vi.fn())
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const { pathname } = new URL(url)
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : {}
    calls.push({ path: pathname, method: init?.method ?? "GET", body })
    if (pathname === "/api/auth/me") return json({ user_id: "u", role: opts.role ?? "owner", org_id: "org-1", user: { full_name: "Dana Park", email: "d@example.com" }, organizations: [{ id: "org-1", name: "Northwind", role: opts.role ?? "owner" }] })
    if (pathname === "/api/voice/status") return json({ tts_enabled: true, stt_enabled: true })
    if (pathname === "/api/conversations" && init?.method === "POST") return json({ id: "c9", title: "New", surface: "desktop", created_at: now, updated_at: now })
    if (pathname === "/api/conversations") return json({ conversations: [{ id: "c1", title: "SLA goal", preview: "Down 14%", surface: "web", created_at: now, updated_at: now, message_count: 2 }] })
    if (pathname === "/api/conversations/c1/messages" || pathname === "/api/conversations/c1") return json({ messages: [{ id: "m1", role: "user", content: "How is it going?", created_at: now }, { id: "m2", role: "assistant", content: "Well.", created_at: now }] })
    if (pathname === "/api/approvals") return json({ approvals: opts.approvals ?? [] })
    if (pathname === "/api/assistant/chat" && replies[0] === BUSY) return replies.shift(), new Response(JSON.stringify({ detail: "Too many requests." }), { status: 429, headers: { "content-type": "application/json" } })
    if (pathname === "/api/assistant/chat") return new Response(replies.shift() ?? ANSWER, { status: 200, headers: { "content-type": "text/event-stream" } })
    return json({})
  }))
  const host = document.createElement("div")
  document.body.replaceChildren(host)
  root = createRoot(host)
  await act(async () => root!.render(<StoreProvider session={session} onSession={() => {}}>{opts.quick ? <QuickAsk /> : <Chat />}</StoreProvider>))
  await tick()
  if (!opts.quick) {
    await act(async () => store!.go("ask"))
    await tick()
  }
  const button = (name: string) => [...host.querySelectorAll<HTMLButtonElement>("button")].find((b) => (b.getAttribute("aria-label") ?? b.textContent ?? "").trim() === name) ?? null
  const press = async (name: string) => {
    const b = button(name)
    if (!b) throw new Error(`No "${name}" button. There are: ${[...host.querySelectorAll("button")].map((x) => x.getAttribute("aria-label") ?? x.textContent).join(" | ")}`)
    await act(async () => b.click())
    await tick()
  }
  const ask = async (text: string) => {
    const box = host.querySelector<HTMLTextAreaElement>(opts.quick ? "textarea#qa" : "textarea#ask-in")!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(box, text)
      box.dispatchEvent(new Event("input", { bubbles: true }))
    })
    await press("Send")
  }
  return { host, button, press, ask }
}
afterEach(async () => {
  await act(async () => root?.unmount())
  root = null
  vi.unstubAllGlobals()
})

it("the sidebar reaches everywhere the app's own menu does", async () => {
  const { host, button, press } = await open({ approvals: [request()] })
  await press("More")
  for (const name of ["New chat", "Search", "Home", "Approvals1", "Assignments", "Activity", "Briefing", "Notifications", "Voice", "Open Gravitre ↗", "Account menu", "Switch workspace, current Northwind"]) expect(button(name), name).not.toBeNull()
  const side = host.querySelector('[aria-label="Conversations"]')!
  // Which conversation waits for a decision, without opening it.
  expect(side.querySelector(".row [aria-label='Needs approval']")).not.toBeNull()
  await press("Hide conversations")
  expect(host.querySelector(".gcd-side")).toBeNull()
  expect(button("Approvals")).not.toBeNull()
  await press("Show conversations")
  expect(host.querySelector(".gcd-side")).not.toBeNull()
})

it("the keyboard shortcut opens search, and results show the last thing said", async () => {
  const { host } = await open()
  await act(async () => void window.dispatchEvent(new KeyboardEvent("keydown", { key: "f", ctrlKey: true })))
  await tick()
  const box = host.querySelector<HTMLInputElement>('[aria-label="Search conversations"]')!
  expect(document.activeElement).toBe(box)
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(box, "goal")
    box.dispatchEvent(new Event("input", { bubbles: true }))
  })
  await tick(400)
  expect(host.querySelector(".row")?.textContent).toContain("Down 14%")
})

it("an answer carries its steps, sources, actions and what to ask next", async () => {
  const { host, press, ask } = await open()
  await ask("How are breaches?")
  expect(host.querySelector(".gc-a strong, .gc-a b")?.textContent).toBe("14%")
  await press("Used 1 step")
  expect(host.textContent).toContain("Searched your knowledge")
  const sources = host.querySelector(".gc-srcs")!
  for (const part of ["1 source", "SLA tickets", "Also used", "Support team", "Left out: HubSpot (2)", "Connect apps on web ↗"]) expect(sources.textContent).toContain(part)
  await press("Good answer")
  expect(calls.find((c) => c.path === "/api/assistant/feedback")?.body).toEqual({ message_id: "answer-1", helpful: true })
  for (const name of ["Copy", "Ask again", "Read aloud"]) expect([...host.querySelectorAll("button")].some((b) => b.getAttribute("aria-label") === name), name).toBe(true)
  await press("What's driving it?")
  expect(calls.filter((c) => c.path === "/api/assistant/chat")).toHaveLength(2)
})

it("an answer without a record of sources lists what its searches found, and each opens", async () => {
  for (const quick of [false, true]) {
    const { host, press, ask } = await open({ replies: [SEARCHED], quick })
    await ask("What is the refund policy?")
    await tick()
    const sources = host.querySelector(".gc-srcs")!
    for (const part of ["2 sources", "Refund policy · Your knowledge", "Price list · Web"]) expect(sources.textContent).toContain(part)
    await press("Refund policy · Your knowledge")
    await tick()
    expect(calls.some((c) => c.path === "/api/rag/passages/p1")).toBe(true)
    await press("Price list · Web")
    expect(sources.textContent).toContain("Pro is $40.")
    await act(async () => root?.unmount())
    root = null
  }
})

it("the message box attaches, picks an agent, talks and sends; the header continues elsewhere", async () => {
  const { host, button, press } = await open()
  for (const name of ["Attach clipboard", "Talk", "Send", "Continue on web"]) expect(button(name), name).not.toBeNull()
  expect(host.querySelector("select#agent-pick")).not.toBeNull()
  await act(async () => host.querySelector<HTMLButtonElement>(".row")!.click())
  await tick()
  await act(async () => host.querySelector<HTMLButtonElement>(".gcd-head [aria-label='More']")!.click())
  const menu = host.querySelector("[role='menu']")!.textContent
  for (const part of ["Started on the web", "New chat", "Search conversations", "Continue by talking", "How Gravitre uses your context"]) expect(menu).toContain(part)
  await press("Continue on web")
  expect(vi.mocked(window.open).mock.calls[0]?.[0]).toMatch(/^https:\/\/app\.test\/ai\?c=c1\b/)
})

it("a question Core turned down can be tried again in its place; one that began can't", async () => {
  const { host, button, press, ask } = await open({ replies: [BUSY, FAILED] })
  await ask("Update the dates")
  await press("Try again")
  expect(host.querySelectorAll(".gc-u")).toHaveLength(1)
  expect(calls.filter((c) => c.path === "/api/assistant/chat")).toHaveLength(2)
  // No step was shown, which proves nothing: some work runs without showing one.
  expect(host.querySelector("[role='alert']")?.textContent).toContain("HubSpot stopped responding. Check this conversation and Approvals before asking again.")
  expect(button("Try again")).toBeNull()
})

it("a waiting request is decided in its own conversation", async () => {
  const { host, button } = await open({ approvals: [request()] })
  expect(host.querySelector(".gc-ok")).toBeNull()
  await act(async () => host.querySelector<HTMLButtonElement>(".row")!.click())
  await tick()
  const card = host.querySelector(".gc-ok")!
  expect(card.textContent).toContain("Set Freshservice ticket 4242 to Pending")
  expect(card.textContent).toContain("Nothing changes until it’s approved")
  expect(button("Review")).not.toBeNull()
  // Looking at the card decides nothing.
  expect(calls.some((c) => c.method === "POST" && c.path.includes("/approvals/"))).toBe(false)
  await act(async () => button("Approve")!.click())
  await tick()
  expect(host.querySelector(".gc-ok")).toBeNull()
})

it("whoever can't decide, or can't see every value here, is sent to the full request", async () => {
  const many = request({ steps: [{ text: "Update the contact", access: "write", app: "hubspot", action: "hubspot.contacts.update", arguments: { a: 1, b: 2 } }, { text: "Send it", access: "write", app: "gmail", action: "gmail.messages.send", arguments: {} }] })
  for (const approval of [request({ viewer_can_approve: false }), many]) {
    const { host, button } = await open({ approvals: [approval] })
    await act(async () => host.querySelector<HTMLButtonElement>(".row")!.click())
    await tick()
    expect(host.querySelector(".gc-ok")).not.toBeNull()
    expect(button("Approve")).toBeNull()
    expect(button("Review")).not.toBeNull()
    await act(async () => root?.unmount())
  }
})

it("Quick Ask keeps its sources, full window, clipboard, agent and voice", async () => {
  const { host, button, ask } = await open({ quick: true })
  for (const name of ["Continue in full window", "Close", "Attach clipboard", "Talk", "Send"]) expect(button(name), name).not.toBeNull()
  await ask("How are breaches?")
  expect(host.querySelector(".gc-srcs")?.textContent).toContain("SLA tickets")
  expect(host.querySelector("select#agent-pick")).not.toBeNull()
})
