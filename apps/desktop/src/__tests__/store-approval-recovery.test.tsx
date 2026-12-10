// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { APPROVAL_UNCONFIRMED } from "../lib/receipt"
import { listUnconfirmed, scopeKey } from "../lib/recovery"
import { StoreProvider, useStore } from "../store"
import { APPROVAL_UNDO_MS } from "../lib/approval-window"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const session: DesktopSession = {
  accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org_a", environment: "production",
  apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app",
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })
const row = (id: string, status = "pending", reviewed_by_name: string | null = null) =>
  ({ id, title: "Send invoice", status, reviewed_by_name, type: "workflow", created_at: new Date().toISOString() })

let latest: ReturnType<typeof useStore> | null = null
function Probe() {
  latest = useStore()
  return null
}

let root: Root
let state: { pending: unknown[]; history: unknown[]; approve: () => Promise<Response> }
let approveCalls = 0

async function mount() {
  root = createRoot(document.createElement("div"))
  await act(async () => root.render(<StoreProvider session={session} onSession={() => {}}><Probe /></StoreProvider>))
  await vi.waitFor(() => expect(latest!.approvals.data.length).toBe(1))
}

const toastTexts = () => latest!.toasts.map((t) => t.text)

beforeEach(() => {
  approveCalls = 0
  state = { pending: [row("apr_1")], history: [], approve: async () => json({ status: "approved" }) }
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.includes("/approve")) {
      approveCalls++
      return state.approve()
    }
    if (url.includes("status=history")) return json({ approvals: state.history })
    if (url.endsWith("/api/approvals")) return json({ approvals: state.pending })
    return json({})
  }))
})

afterEach(async () => {
  await act(async () => root.unmount())
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.useRealTimers()
  localStorage.clear()
  latest = null
})

async function approveAndWait() {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  await act(async () => latest!.approveWithUndo(latest!.approvals.data[0]))
  await act(async () => { await vi.advanceTimersByTimeAsync(APPROVAL_UNDO_MS + 50) })
  vi.useRealTimers()
}

describe("desktop approvals without a confirmed answer", () => {
  it("doesn't send an approval while offline, and says it wasn't sent", async () => {
    await mount()
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false)
    await approveAndWait()
    expect(approveCalls).toBe(0)
    expect(toastTexts()).toContain("You're offline, so the approval for Send invoice wasn't sent. It's still waiting for you.")
    expect(listUnconfirmed(scopeKey("org_a", "production"))).toEqual([])
    // "Still waiting for you" must be true: it is back in the queue, not hidden as if sent.
    expect(latest!.holding.has("apr_1")).toBe(false)
    expect(latest!.approvals.data.map((a) => a.id)).toEqual(["apr_1"])
  })

  it("keeps an unconfirmed approval and settles it from Core's history on the next load", async () => {
    await mount()
    state.approve = async () => { throw new TypeError("Failed to fetch") }
    await approveAndWait()
    await vi.waitFor(() => expect(toastTexts()).toContain(APPROVAL_UNCONFIRMED))
    expect(approveCalls).toBe(1)
    expect(listUnconfirmed(scopeKey("org_a", "production")).map((e) => e.id)).toEqual(["apr_1"])

    // Core applied it after all: it now shows in history, decided by this person.
    state.pending = []
    state.history = [row("apr_1", "approved", "Dana")]
    await act(async () => { await latest!.refresh("approvals") })
    await vi.waitFor(() =>
      expect(toastTexts()).toContain("Your earlier decision on Send invoice is confirmed: Core recorded it as approved by Dana."))
    expect(listUnconfirmed(scopeKey("org_a", "production"))).toEqual([])
    expect(approveCalls).toBe(1)
  })
})
