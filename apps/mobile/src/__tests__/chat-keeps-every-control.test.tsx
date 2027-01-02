// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { ApiError, StreamError, type Conversation } from "@companion/api"
import { Ask, CLIPBOARD_BLOCKED } from "../screens/Ask"

/** Everything Chat on the phone could do before its redesign, still here and still working, on both platforms. */
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const conv: Conversation = { id: "c1", title: "SLA goal", preview: "Down 14%", updatedAt: "2026-12-10T10:00:00Z", createdAt: "2026-12-10T10:00:00Z", messageCount: 1, surface: "desktop" }
const answer = {
  text: "Down **14%**. See [the report](https://example.com/r).", pendingTask: null, messageId: "answer-1", suggestions: ["What's driving it?"],
  steps: [{ toolCallId: "1", toolName: "searchKnowledgeBase", args: {}, state: "result" as const, result: { results: [{}] } }],
  sources: { summary: null, used: [{ name: "SLA tickets", kind: "Zendesk", texts: ["41 tickets."] }, { name: "Support team", kind: "Memory" }], skipped: [{ reason: "not_connected", label: "HubSpot", count: 2 }] },
}
const fake = (over = {}) => ({
  conversations: vi.fn(async () => [conv]), messages: vi.fn(async () => [{ id: "a", role: "assistant" as const, content: "Well.", createdAt: "" }]),
  createConversation: vi.fn(async () => ({ ...conv, id: "new" })), chat: vi.fn(async (_args: { message: string; history: unknown[] }) => answer), passage: vi.fn(),
  voiceStatus: vi.fn(async () => ({ enabled: true, reason: null })), speak: vi.fn(), goodAnswer: vi.fn(async () => undefined), ...over,
})

let host: HTMLDivElement
let root: Root
beforeEach(() => { host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
afterEach(() => { act(() => root.unmount()); host.remove(); delete document.documentElement.dataset.platform; vi.unstubAllGlobals() })
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
const name = (b: Element) => (b.getAttribute("aria-label") ?? b.textContent ?? "").trim()
const button = (text: string) => [...host.querySelectorAll("button")].find((b) => name(b) === text)
const press = async (text: string) => {
  const b = button(text)
  if (!b) throw new Error(`No "${text}". There are: ${[...host.querySelectorAll("button")].map(name).join(" | ")}`)
  await act(async () => b.click())
  await flush()
}
const say = async (text: string) => {
  const box = host.querySelector("textarea")!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(box, text)
    box.dispatchEvent(new Event("input", { bubbles: true }))
  })
  await press("Send")
}
const show = async (api: ReturnType<typeof fake>, platform: "ios" | "android", props = {}) => {
  document.documentElement.dataset.platform = platform
  await act(async () => root.render(<Ask api={api as never} stillCurrent={() => true} openApprovals={() => {}} initiallyOnline onTalk={() => {}} {...props} />))
  await flush()
}

for (const platform of ["ios", "android"] as const) {
  it(`${platform}: a new chat starts by typing, talking or a suggestion, and says what is waiting`, async () => {
    const api = fake()
    const onTalk = vi.fn()
    const openApprovals = vi.fn()
    await show(api, platform, { waiting: 2, onTalk, openApprovals })
    await press(platform === "ios" ? "New conversation" : "New chat")
    await press("2 approvals waiting")
    expect(openApprovals).toHaveBeenCalledTimes(1)
    await press("Talk")
    expect(onTalk).toHaveBeenCalledWith(null)
    await press("What changed today?")
    expect(api.chat.mock.calls[0]![0]).toMatchObject({ message: "What changed today?" })
  })

  it(`${platform}: an answer keeps its formatting, steps, sources and actions; a link opens in the browser`, async () => {
    const api = fake()
    const openPage = vi.fn()
    const onTalk = vi.fn()
    await show(api, platform, { openPage, onTalk })
    await act(async () => host.querySelector<HTMLButtonElement>("button.conv")!.click())
    await flush()
    expect(host.textContent).toContain("Started on Desktop")
    await say("How are breaches?")
    expect(host.querySelector(".gc-a:has(b) b")?.textContent).toBe("14%")
    await act(async () => host.querySelector<HTMLAnchorElement>(".gc-a a")!.click())
    expect(openPage).toHaveBeenCalledWith("https://example.com/r")
    await press("Used 1 step")
    for (const part of ["Searched your knowledge", "1 source", "SLA tickets", "Also used", "Support team", "Left out: HubSpot (2)"]) expect(host.textContent).toContain(part)
    for (const action of ["Copy", "Ask again", "Read aloud", "New chat", "Back to conversations", "Add from clipboard"]) expect(button(action), action).toBeDefined()
    await press("Good answer")
    expect(api.goodAnswer).toHaveBeenCalledWith("answer-1")
    await press("Continue by talking")
    expect(onTalk).toHaveBeenCalledWith({ id: "c1", title: "SLA goal" })
    await press("What's driving it?")
    expect(api.chat).toHaveBeenCalledTimes(2)
  })
}

it("asking again is offered only when Core turned the question down, and takes its place", async () => {
  const chat = vi.fn(async (_a: unknown, _e: { onSteps?: (s: unknown[]) => void }) => answer)
  chat.mockRejectedValueOnce(new ApiError("Too many requests.", 429))
  await show(fake({ chat }), "ios")
  await press("New conversation")
  await say("Update the dates")
  await press("Try again")
  expect(host.querySelector('[role="alert"]')).toBeNull()
  expect(host.querySelectorAll(".gc-u")).toHaveLength(1)

  // It began, and a typed "yes" shows no step even when it writes.
  chat.mockRejectedValueOnce(new StreamError("HubSpot stopped responding.", 500))
  await say("Update them")
  expect(host.querySelector('[role="alert"]')?.textContent).toContain("Check this conversation and Approvals before asking again.")
  expect(button("Try again")).toBeUndefined()
  chat.mockRejectedValueOnce(new DOMException("Stopped", "AbortError"))
  await say("Once more")
  expect(host.textContent).toContain("Stopped.")
  expect(button("Ask again")).toBeUndefined()
})

it("copied text goes with the question, can be taken off, and a blocked clipboard says what to do", async () => {
  const api = fake()
  const readText = vi.fn(async () => "INV-1\nINV-2")
  vi.stubGlobal("navigator", { ...navigator, onLine: true, clipboard: { readText } })
  await show(api, "android")
  await press("New chat")
  await press("Add from clipboard")
  await press("Remove Clipboard · 2 lines")
  expect(host.querySelector(".gc-file")).toBeNull()
  await press("Add from clipboard")
  await say("Chase these")
  expect(api.chat.mock.calls[0]![0].message).toContain("INV-1\nINV-2")
  readText.mockRejectedValueOnce(new Error("denied"))
  await press("Add from clipboard")
  expect(host.textContent).toContain(CLIPBOARD_BLOCKED)
})

it("Android's menu reaches a new chat, talking and search", async () => {
  await show(fake(), "android")
  await act(async () => host.querySelector<HTMLButtonElement>("button.conv")!.click())
  await flush()
  await press("More")
  expect([...host.querySelectorAll('[role="menuitem"]')].map(name)).toEqual(["New chat", "Continue by talking", "Search conversations"])
  await press("Search conversations")
  expect(host.querySelector("#conversation-search")).not.toBeNull()
})
