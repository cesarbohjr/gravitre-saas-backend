// @vitest-environment jsdom
/**
 * Every control Chat had before the redesign, on every window size. The design shows few buttons, so the
 * rest are in a menu; this opens the real windows with the real chat body and finds each one by name.
 */
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { choose, menuItem, menuItems, openMenu, openSubmenu, prepareMenus } from "../helpers/chat-menu"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/home",
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({}),
}))
vi.mock("@/hooks/use-account-profile", () => ({
  useAccountProfile: () => ({ displayName: "Dana Whitfield", email: "dana@example.com" }),
}))
vi.mock("@/components/gravitre/ai-left-panel", () => ({ GravitreAILeftPanel: () => null }))
vi.mock("@/components/gravitre/ai-right-panel", () => ({ GravitreAIRightPanel: () => null }))
const swr = vi.hoisted(() => ({
  "/api/approvals": { approvals: [{ status: "pending" }] },
  "assistant-org-context": {
    counts: { agents: 1, workflows: 1, connectors: 2 },
    agents: [{ id: "a", name: "Support" }],
    workflows: [{ id: "w", name: "Lead triage" }],
    connectors: [{ id: "c", name: "HubSpot", type: "hubspot" }, { id: "z", name: "Zendesk", type: "zendesk" }],
  },
}) as Record<string, unknown>)
vi.mock("swr", () => ({
  default: (key: unknown) => ({ data: typeof key === "string" ? swr[key] : undefined, mutate: vi.fn(), isLoading: false }),
  mutate: vi.fn(),
  useSWRConfig: () => ({ mutate: vi.fn() }),
}))

import { GravitreAIFloatBridge } from "@/app/(app)/ai/_components/ai-workspace-float-bridge"
import { GravitreAIMobileSheetBridge } from "@/app/(app)/ai/_components/ai-mobile-sheet-bridge"
import { GravitreAIWorkspaceShellBridge } from "@/app/(app)/ai/_components/ai-workspace-shell-bridge"
import type { ChatSurfaceProps, ChatSurfaceTools } from "@/app/(app)/ai/_components/chat-body"
import { GravitreAIWorkspaceProvider } from "@/components/gravitre/ai-workspace-provider"
import { parseChatError } from "@/lib/chat-errors"
import { CHAT_BACKGROUND_THEMES } from "@/lib/chat-background-themes"

prepareMenus()
// A browser that can read aloud, and a request long enough for its own panel of steps.
vi.stubGlobal("SpeechSynthesisUtterance", class {})
Object.assign(window, { speechSynthesis: { getVoices: () => [], cancel() {}, speak() {}, addEventListener() {}, removeEventListener() {} } })
const STEPS = ["Completed: Read tickets", "Completed: Compare owners", "Running: Check due dates"]
let container: HTMLDivElement
let root: Root | null = null
beforeEach(() => {
  window.localStorage.clear()
  container = document.createElement("div")
  document.body.appendChild(container)
})
afterEach(() => {
  if (root) act(() => root!.unmount())
  root = null
  document.body.innerHTML = ""
})

const tools = () => ({
  onNewChat: vi.fn(),
  onOpenHistory: vi.fn(),
  onEditResend: vi.fn(),
  onCopyText: vi.fn(),
  onCopyLink: vi.fn(),
  onSaveQuestion: vi.fn(),
  followUps: ["Who owns the refunds?"],
  onFollowUp: vi.fn(),
  onGoodAnswer: vi.fn(),
  goodAnswer: "idle" as const,
  attach: { files: [{ key: "f", name: "Plan.pdf" }], onBrowse: vi.fn(), onRemove: vi.fn() },
  session: {
    name: "Gravitre",
    department: "all",
    onDepartmentChange: vi.fn(),
    persona: "default",
    onPersonaChange: vi.fn(),
    chatMode: "fast" as const,
    onChatModeChange: vi.fn(),
    voice: { label: "Talia", value: "a", options: [{ value: "a", label: "Talia" }, { value: "b", label: "Eddie" }], onChange: vi.fn() },
  },
  background: { value: "plain" as const, onChange: vi.fn() },
  extras: createElement("button", { type: "button", "aria-label": "Microphone settings" }),
}) satisfies ChatSurfaceTools

const message = (id: string, role: "user" | "assistant", text: string) => ({ id, role, parts: [{ type: "text" as const, text }] })

function chat(t: ChatSurfaceTools, over: Partial<ChatSurfaceProps> = {}): ChatSurfaceProps {
  return {
    messages: [message("u", "user", "What changed?"), message("a", "assistant", "Two tickets are **late**.")],
    status: "ready",
    contextSources: { summary: "Used 1 document.", used: [{ name: "Refunds", kind: "Notion", passages: ["p"] }], skipped: [] },
    conversationId: "c1",
    conversationTitle: "Tickets",
    onRegenerate: vi.fn(),
    input: "",
    onInputChange: vi.fn(),
    onSubmit: vi.fn(),
    canSubmit: false,
    voiceEntitled: true,
    tools: t,
    ...over,
  }
}

const shell = (mode: "expanded" | "fullscreen") =>
  function Shell(c: ChatSurfaceProps) {
    return createElement(GravitreAIWorkspaceShellBridge, {
    ...c,
    mode,
    presence: "ready",
    onMinimizeToFloat: vi.fn(),
    onEnterFullscreen: vi.fn(),
    onExitFullscreen: vi.fn(),
    onClose: vi.fn(),
    leftPanelProps: {} as never,
    leftCollapsed: true,
    onToggleLeft: vi.fn(),
    rightPanelProps: { progressSteps: STEPS },
    rightCollapsed: true,
    onToggleRight: vi.fn(),
    liveActivityOpen: false,
    onToggleLiveActivity: vi.fn(),
  })
  }

const WINDOWS: Record<string, { render: (c: ChatSurfaceProps) => React.ReactElement; buttons: string[]; menu: string[] }> = {
  "centred window": {
    render: shell("expanded"),
    buttons: ["New chat", "Dock to side", "Fullscreen", "Minimize to helper"],
    menu: ["Show conversation history", "Show inspector", "Show live activity", "Show request progress", "Collapse to floating window"],
  },
  "full screen": {
    render: shell("fullscreen"),
    buttons: ["New chat", "Exit fullscreen", "Minimize to helper"],
    menu: ["Show conversation history", "Show inspector", "Show live activity", "Show request progress", "Collapse to floating window"],
  },
  "floating window": {
    render: (c) => createElement(GravitreAIFloatBridge, { ...c, presence: "ready", onClose: vi.fn(), onExpand: vi.fn(), onEnterFullscreen: vi.fn() }),
    buttons: ["Expand", "Minimize to helper"],
    menu: ["New chat", "Show conversation history", "Fullscreen"],
  },
  "phone-width sheet": {
    render: (c) =>
      createElement(GravitreAIMobileSheetBridge, {
        ...c,
        mode: "float",
        presence: "ready",
        onModeChange: vi.fn(),
        onClose: vi.fn(),
        onOpenHistory: vi.fn(),
        progressSteps: STEPS,
      }),
    buttons: ["Chat history", "Expand", "Minimize to helper"],
    menu: ["New chat", "Show the steps", "Show request progress"],
  },
}

const names = () =>
  [...document.querySelectorAll("button, textarea, summary")].map((el) => (el.getAttribute("aria-label") ?? el.textContent ?? "").trim())
const show = (element: React.ReactElement) => {
  root = createRoot(container)
  act(() => root!.render(createElement(GravitreAIWorkspaceProvider, null, element)))
}
const has = (name: string) => expect(names(), name).toContain(name)

describe.each(Object.entries(WINDOWS))("the %s keeps every Chat control", (_, surface) => {
  it("under each message, on the message box and in the header", async () => {
    const t = tools()
    show(surface.render(chat(t)))
    for (const name of [
      ...surface.buttons,
      "Edit & resend", "Save question", "Copy text", "Copy link", "Regenerate", "Good answer", "Why this answer?", "Who owns the refunds?",
      "Message Gravitre", "Browse files", "Remove Plan.pdf", "Microphone settings",
    ]) has(name)
    expect(names().join(" | ")).toContain("Read response aloud")
    expect(names().some((name) => /voice/i.test(name))).toBe(true)
    expect(names().join(" | ")).toMatch(/1 source/)
    expect(document.querySelector("strong")?.textContent).toBe("late")

    const click = (name: string) => act(() => ([...document.querySelectorAll("button")].find((b) => (b.getAttribute("aria-label") ?? b.textContent ?? "").trim() === name) as HTMLElement).click())
    click("Browse files")
    click("Remove Plan.pdf")
    click("Who owns the refunds?")
    click("Good answer")
    expect(t.attach.onBrowse).toHaveBeenCalledOnce()
    expect(t.attach.onRemove).toHaveBeenCalledWith("f")
    expect(t.onFollowUp).toHaveBeenCalledWith("Who owns the refunds?")
    expect(t.onGoodAnswer).toHaveBeenCalledOnce()
  })

  it("in its menu", async () => {
    const t = tools()
    show(surface.render(chat(t)))
    await openMenu()
    for (const label of [...surface.menu, "Chat background", "View audit trail", "How Gravitre keeps you in control"])
      expect(menuItem(label), `${label} in: ${menuItems().map((i) => i.textContent).join(" | ")}`).toBeTruthy()
    await openSubmenu("Chat background")
    for (const theme of CHAT_BACKGROUND_THEMES) expect(menuItem(theme.label), theme.label).toBeTruthy()
    await choose(CHAT_BACKGROUND_THEMES.at(-1)!.label)
    expect(t.background.onChange).toHaveBeenCalledWith(CHAT_BACKGROUND_THEMES.at(-1)!.id)
  })

  it("for who answers and how", async () => {
    const t = tools()
    show(surface.render(chat(t)))
    await openMenu("Change how this chat answers")
    for (const label of ["Department", "Response style", "Speed", "Spoken voice"]) expect(menuItem(label), label).toBeTruthy()
    await openSubmenu("Speed")
    await choose("Agent")
    expect(t.session.onChatModeChange).toHaveBeenCalledWith("deep")
  })

  it("on an empty chat", () => {
    const onInputChange = vi.fn()
    const t = { ...tools(), followUps: null }
    show(surface.render(chat(t, { messages: [], onInputChange })))
    for (const name of ["Message Gravitre", "Browse files", "What changed today?", "What needs my approval?", "More ideas"]) has(name)
    expect(document.querySelector('a[href="/approvals"]')?.textContent).toBe("1 approval waiting")
    act(() => ([...document.querySelectorAll("button")].find((b) => b.textContent === "What changed today?") as HTMLElement).click())
    // Put in the message box for the person to send; never sent for them.
    expect(onInputChange).toHaveBeenCalledWith("What changed today?")
  })
})

it("never shows a person the raw body of an error", () => {
  for (const raw of ["{}", '{"detail":[{"loc":["body"]}]}', "<!DOCTYPE html><html></html>"])
    expect(parseChatError(new Error(raw))).toBe("Gravitre couldn’t answer that message")
})

it("the two small windows still offer a way back to the page's side and the details of a message that failed", async () => {
  show(WINDOWS["floating window"].render(chat(tools(), { status: "error" })))
  has("Details")
  await openMenu()
  expect(menuItem("Details of the last message")).toBeTruthy()
})
