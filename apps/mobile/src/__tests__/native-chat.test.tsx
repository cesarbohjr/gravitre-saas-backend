// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { Conversation } from "@companion/api"
import { Ask, startedOn, whenLabel } from "../screens/Ask"
import { Voice } from "../screens/Voice"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const conv = (id: string, title: string, surface: Conversation["surface"] = null): Conversation => ({ id, title, preview: "Twelve open.", updatedAt: new Date().toISOString(), createdAt: "", messageCount: 2, surface })

let host: HTMLDivElement
let root: Root
beforeEach(() => { host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
afterEach(() => { act(() => root.unmount()); host.remove(); document.documentElement.removeAttribute("data-platform"); vi.useRealTimers() })
const flush = () => act(async () => { for (let i = 0; i < 3; i++) await new Promise((r) => setTimeout(r, 0)) })
const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes(text)) as HTMLButtonElement | undefined

describe("Ask list, native design", () => {
  it("names where Core says a conversation started, and no device Core didn't name", () => {
    expect(startedOn("desktop")?.text).toBe("Started on Desktop")
    expect(startedOn("web")?.icon).toBe("globe")
    expect(startedOn("mobile")?.text).toBe("Started on phone")
    expect(startedOn(null)).toBeNull()
  })

  it("dates a conversation by time today, then Yesterday, weekday, date", () => {
    const now = new Date(2026, 11, 10, 12, 0)
    expect(whenLabel(new Date(2026, 11, 10, 9, 12).toISOString(), now)).toMatch(/9:12/)
    expect(whenLabel(new Date(2026, 11, 9, 9, 0).toISOString(), now)).toBe("Yesterday")
    expect(whenLabel(new Date(2026, 11, 7, 9, 0).toISOString(), now)).toMatch(/Mon/)
    expect(whenLabel("not a date", now)).toBe("")
  })

  it("shows the surface line, and Android searches Core and shows only the latest answer", async () => {
    document.documentElement.setAttribute("data-platform", "android")
    let slow!: (v: Conversation[]) => void
    const conversations = vi.fn(async (q = "") =>
      q === "inv" ? new Promise<Conversation[]>((r) => { slow = r }) : q === "invoices" ? [conv("c2", "Invoices this week", "desktop")] : [conv("c1", "Northwind outreach", "web")],
    )
    const api = { conversations, messages: vi.fn(async () => []), createConversation: vi.fn(), chat: vi.fn() }
    await act(async () => root.render(<Ask api={api as never} stillCurrent={() => true} openApprovals={() => {}} initiallyOnline onTalk={() => {}} />))
    await flush()
    expect(host.textContent).toContain("Started on Web")
    expect(button("New chat")).toBeDefined()
    const input = host.querySelector("#conversation-search") as HTMLInputElement
    const typeIn = async (v: string) => act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, v)
      input.dispatchEvent(new Event("input", { bubbles: true }))
      await new Promise((r) => setTimeout(r, 350))
    })
    await typeIn("inv")
    await typeIn("invoices")
    await flush()
    await act(async () => slow([conv("old", "Stale answer")]))
    await flush()
    expect(conversations).toHaveBeenCalledWith("invoices")
    expect(host.textContent).toContain("Invoices this week")
    expect(host.textContent).not.toContain("Stale answer")
  })

  it("a conversation is a pushed page; Core's pending task shows its steps and only a way to Approvals", async () => {
    const openApprovals = vi.fn()
    const api = {
      conversations: vi.fn(async () => [conv("c1", "Northwind outreach", "web")]),
      messages: vi.fn(async () => [{ id: "u", role: "user" as const, content: "Find the lead", createdAt: "" }]),
      createConversation: vi.fn(),
      chat: vi.fn(async () => ({ text: "Drafted.", sources: null, pendingTask: { title: "Update Jordan Lee in HubSpot", status: "pending", steps: ["Lifecycle stage: Lead → MQL", "Lead status: New → Attempting", "Owner: Rhea"] } })),
    }
    await act(async () => root.render(<Ask api={api as never} stillCurrent={() => true} openApprovals={openApprovals} initiallyOnline onTalk={() => {}} />))
    await flush()
    await act(async () => button("Northwind outreach")!.click())
    await flush()
    expect(host.querySelector(".detail-page")).not.toBeNull()
    expect(document.activeElement?.id).toBe("conversation-heading")
    expect(host.textContent).toContain("Started on Web")
    const box = host.querySelector("textarea") as HTMLTextAreaElement
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(box, "Go")
      box.dispatchEvent(new Event("input", { bubbles: true }))
    })
    await act(async () => button("Send")!.click())
    await flush()
    const card = host.querySelector(".gc-ok") as HTMLElement
    expect(card.textContent).toContain("Lifecycle stage: Lead → MQL")
    expect(card.textContent).toContain("+1 more step")
    expect([...card.querySelectorAll("button")].map((b) => b.textContent)).toEqual(["Review in Approvals"])
    await act(async () => button("Review in Approvals")!.click())
    expect(openApprovals).toHaveBeenCalledTimes(1)
  })

  it("opens straight on the conversation Talk handed back", async () => {
    const api = { conversations: vi.fn(async () => []), messages: vi.fn(async () => [{ id: "a", role: "assistant" as const, content: "Three customers.", createdAt: "" }]), createConversation: vi.fn(), chat: vi.fn() }
    await act(async () => root.render(<Ask api={api as never} stillCurrent={() => true} openApprovals={() => {}} initiallyOnline openAt={{ id: "c9", title: "Invoices" }} />))
    await flush()
    expect(api.messages).toHaveBeenCalledWith("c9")
    expect(host.querySelector("#conversation-heading")?.textContent).toBe("Invoices")
    expect(host.textContent).toContain("Three customers.")
  })
})

describe("Talk, native design", () => {
  const voiceApi = () => ({
    voiceStatus: vi.fn(async () => ({ enabled: true, reason: null })),
    messages: vi.fn(async () => [{ id: "m", role: "user" as const, content: "Who is overdue?", createdAt: "" }]),
    transcribe: vi.fn(), createConversation: vi.fn(), chat: vi.fn(), speak: vi.fn(),
  })

  it("names the workspace, and End and Type leave Talk; Type goes to the conversation Talk is in", async () => {
    const onEnd = vi.fn()
    const onType = vi.fn()
    await act(async () => root.render(<Voice api={voiceApi() as never} stillCurrent={() => true} openApprovals={() => {}} initiallyOnline continuing={{ id: "c9", title: "Invoices" }} workspace="Acme" onEnd={onEnd} onType={onType} />))
    await flush()
    expect(host.querySelector(".talk-pill")?.textContent).toBe("Talking with Gravitre · Acme")
    expect(host.querySelector(".detail-page")).not.toBeNull()
    await act(async () => button("Type")!.click())
    expect(onType).toHaveBeenCalledWith({ id: "c9", title: "Invoices" })
    await act(async () => button("End")!.click())
    expect(onEnd).toHaveBeenCalledTimes(1)
  })

  it("with nothing said yet, Type hands back no conversation; Voice off shows no circle", async () => {
    const onType = vi.fn()
    const api = { ...voiceApi(), voiceStatus: vi.fn(async () => ({ enabled: false, reason: "Voice is turned off for this workspace or your seat." })) }
    document.documentElement.setAttribute("data-platform", "android")
    await act(async () => root.render(<Voice api={api as never} stillCurrent={() => true} openApprovals={() => {}} initiallyOnline workspace="Acme" onEnd={() => {}} onType={onType} />))
    await flush()
    expect(host.querySelector(".talk-pill")?.textContent).toBe("Talk · Acme")
    expect(host.querySelector(".orb")).toBeNull()
    await act(async () => button("Type")!.click())
    expect(onType).toHaveBeenCalledWith(null)
  })
})
