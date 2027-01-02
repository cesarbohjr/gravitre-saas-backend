// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError, createApi, type Conversation } from "@companion/api"
import { ASK_UNCONFIRMED } from "@companion/ask-failure"
import { Ask, ASK_OFFLINE } from "../screens/Ask"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const conv = (id: string, title: string): Conversation => ({ id, title, preview: null, updatedAt: "2026-12-10T10:00:00Z", createdAt: "2026-12-10T10:00:00Z", messageCount: 1, surface: null })

function fakeApi(over: Partial<Record<string, unknown>> = {}) {
  return {
    conversations: vi.fn(async () => [conv("c1", "Invoices this week")]),
    messages: vi.fn(async () => [{ id: "u1", role: "user" as const, content: "How many invoices?", createdAt: "" }, { id: "a1", role: "assistant" as const, content: "Twelve.", createdAt: "" }]),
    createConversation: vi.fn(async (title: string) => conv("new", title)),
    chat: vi.fn(async (_args: unknown, events: { onText?: (t: string) => void }) => {
      events.onText?.("Working on")
      return { text: "Working on it.", sources: null, pendingTask: null }
    }),
    ...over,
  }
}

describe("Ask (Nexus) on the phone", () => {
  let host: HTMLDivElement
  let root: Root
  let current = true
  beforeEach(() => { current = true; host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals() })
  const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes(text)) as HTMLButtonElement | undefined
  const render = async (api: ReturnType<typeof fakeApi>, opts: { online?: boolean; openApprovals?: () => void } = {}) => {
    await act(async () => root.render(<Ask api={api as never} stillCurrent={() => current} openApprovals={opts.openApprovals ?? (() => {})} initiallyOnline={opts.online ?? true} />))
    await flush()
  }
  const type = async (text: string) => {
    const box = host.querySelector("textarea") as HTMLTextAreaElement
    await act(async () => {
      const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!
      set.call(box, text)
      box.dispatchEvent(new Event("input", { bubbles: true }))
    })
  }
  const submit = async () => { await act(async () => button("Send")!.click()); await flush() }

  it("shows what an answer used, opening at the text it read", async () => {
    const used = [{ name: "Refunds", kind: "Your knowledge", passages: ["p1"] }, { name: "Memory", kind: "Memory" }]
    const api = { ...fakeApi({ chat: vi.fn(async () => ({ text: "Thirty days.", sources: { summary: "", used, skipped: [] }, pendingTask: null })) } as never), passage: vi.fn(async () => "Within 30 days.") }
    await render(api as never)
    await act(async () => button("New conversation")!.click())
    await type("How long?")
    await submit()
    expect(host.querySelector(".gc-srcs summary")!.textContent).toContain("1 source")
    await act(async () => button("Refunds")!.click())
    expect(api.passage).toHaveBeenCalledWith("p1")
    expect(host.querySelector(".gc-srcs blockquote")!.textContent).toBe("Within 30 days.")
  })

  it("lists the workspace's conversations and opens one with its history", async () => {
    const api = fakeApi()
    await render(api)
    await act(async () => button("Invoices this week")!.click())
    await flush()
    expect(api.messages).toHaveBeenCalledWith("c1")
    expect(host.textContent).toContain("How many invoices?")
    expect(host.textContent).toContain("Twelve.")
  })

  it("a new conversation claims no surface, sends once, and shows the streamed answer", async () => {
    const api = fakeApi()
    await render(api)
    await act(async () => button("New conversation")!.click())
    await type("Chase overdue invoices")
    await submit()
    expect(api.createConversation).toHaveBeenCalledWith("Chase overdue invoices", null)
    expect(api.chat).toHaveBeenCalledTimes(1)
    expect((api.chat.mock.calls[0] as unknown[])[0]).toMatchObject({ message: "Chase overdue invoices", conversationId: "new", history: [], surface: null })
    expect(host.textContent).toContain("Working on it.")
  })

  it("an answer waiting on approval points to Approvals", async () => {
    const openApprovals = vi.fn()
    const api = fakeApi({ chat: vi.fn(async () => ({ text: "", sources: null, pendingTask: { title: "Refund $40", status: "pending", steps: [] } })) })
    await render(api, { openApprovals })
    await act(async () => button("Invoices this week")!.click())
    await flush()
    await type("Refund the customer")
    await submit()
    expect(host.textContent).toContain("Waiting for approval: Refund $40")
    await act(async () => button("Review in Approvals")!.click())
    expect(openApprovals).toHaveBeenCalledTimes(1)
  })

  it("offline: nothing is sent and the screen says so", async () => {
    const api = fakeApi()
    await render(api, { online: false })
    await act(async () => button("New conversation")!.click())
    await type("Anything")
    await submit()
    expect(api.createConversation).not.toHaveBeenCalled()
    expect(api.chat).not.toHaveBeenCalled()
    expect(host.textContent).toContain(ASK_OFFLINE)
  })

  it("no answer (dropped connection or server error) says the message may have arrived, and nothing is resent", async () => {
    for (const failure of [new TypeError("Failed to fetch"), new ApiError("Bad gateway", 502)]) {
      const api = fakeApi({ chat: vi.fn(async () => { throw failure }) })
      await render(api)
      await act(async () => button("Invoices this week")!.click())
      await flush()
      await type("Pay the vendor")
      await submit()
      expect(api.chat).toHaveBeenCalledTimes(1)
      expect(host.querySelector('[role="alert"]')?.textContent).toBe(`Not confirmed. ${ASK_UNCONFIRMED}`)
      // Asking twice could do the work twice, so that isn't offered.
      expect(button("Try again")).toBeUndefined()
      expect((host.querySelector("textarea") as HTMLTextAreaElement).value).toBe("")
      await act(async () => root.unmount())
      root = createRoot(host)
    }
  })

  it("Core's refusal is shown as Core said it", async () => {
    const api = fakeApi({ chat: vi.fn(async () => { throw new ApiError("You don't have access to Nexus in this workspace.", 403) }) })
    await render(api)
    await act(async () => button("Invoices this week")!.click())
    await flush()
    await type("Hi")
    await submit()
    expect(host.querySelector('[role="alert"]')?.textContent).toBe("This wasn’t sent. You don't have access to Nexus in this workspace.")
  })

  it("after a workspace switch: a late answer isn't shown, and a conversation started in the old workspace isn't asked in", async () => {
    let finish!: (v: { text: string; sources: null; pendingTask: null }) => void
    const api = fakeApi({ chat: vi.fn(() => new Promise((r) => (finish = r))) })
    await render(api)
    await act(async () => button("Invoices this week")!.click())
    await flush()
    await type("Summarise")
    await submit()
    current = false
    await act(async () => finish({ text: "Old workspace answer", sources: null, pendingTask: null }))
    await flush()
    expect(host.textContent).not.toContain("Old workspace answer")

    current = true
    let created!: (c: Conversation) => void
    const api2 = fakeApi({ createConversation: vi.fn(() => new Promise<Conversation>((r) => (created = r))) })
    await act(async () => root.unmount())
    root = createRoot(host)
    await render(api2)
    await act(async () => button("New conversation")!.click())
    await type("Start something")
    await submit()
    current = false
    await act(async () => created(conv("late", "Start something")))
    await flush()
    expect(api2.chat).not.toHaveBeenCalled()
  })
})

describe("shared client: creating a conversation without a surface", () => {
  it("sends no surface when given null, and desktop's default is unchanged", async () => {
    const bodies: unknown[] = []
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => { bodies.push(JSON.parse(String(init.body))); return Response.json({ id: "c9", title: "x" }) }))
    const session = { accessToken: "a", refreshToken: "r", expiresAt: null, orgId: "o", environment: "production", apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app" }
    const api = createApi({ get: () => session, set: () => {} })
    await api.createConversation("Hello", null)
    await api.createConversation("Hello")
    expect(bodies).toEqual([{ title: "Hello" }, { title: "Hello", surface: "desktop" }])
    vi.unstubAllGlobals()
  })

  it("chat sends no surface when given null; desktop stays desktop and spoken stays voice", async () => {
    const surfaces: unknown[] = []
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body)) as Record<string, unknown>
      surfaces.push("surface" in body ? body.surface : "(none)")
      return Response.json({ reply: "ok" })
    }))
    const session = { accessToken: "a", refreshToken: "r", expiresAt: null, orgId: "o", environment: "production", apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app" }
    const api = createApi({ get: () => session, set: () => {} })
    const turn = { history: [], message: "Hi", conversationId: "c1", agentId: null }
    await api.chat({ ...turn, surface: null })
    await api.chat(turn)
    await api.chat({ ...turn, spoken: true, surface: null })
    expect(surfaces).toEqual(["(none)", "desktop", "voice"])
    vi.unstubAllGlobals()
  })

  it("reads Core's mobile origin; an unknown origin still reads as none", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ conversations: [
      { id: "p1", title: "From the phone", surface: "mobile", created_at: "2026-12-10T10:00:00Z" },
      { id: "p2", title: "Elsewhere", surface: "watch", created_at: "2026-12-10T10:00:00Z" },
    ] })))
    const session = { accessToken: "a", refreshToken: "r", expiresAt: null, orgId: "o", environment: "production", apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app" }
    const api = createApi({ get: () => session, set: () => {} })
    const list = await api.conversations()
    expect(list.map((c) => [c.id, c.surface])).toEqual([["p1", "mobile"], ["p2", null]])
    vi.unstubAllGlobals()
  })
})
