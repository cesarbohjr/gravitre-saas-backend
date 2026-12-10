// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { StoreProvider, useStore } from "../store"
import { APPROVAL_UNDO_MS } from "../lib/approval-window"
import { jobScopeKey, listUnconfirmed, markUnconfirmed, scopeKey } from "../lib/recovery"

const invoked: Array<{ cmd: string; args: unknown }> = []
vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(async (cmd: string, args: unknown) => {
    invoked.push({ cmd, args })
    return null
  }),
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/** Sign-out ends everything the session started: no queued approval is sent, no late answer lands. */
const session: DesktopSession = {
  accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org_a", environment: "production",
  apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app",
}
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })
const row = (id: string) => ({ id, title: "Send invoice", status: "pending", type: "workflow", created_at: new Date().toISOString() })

let latest: ReturnType<typeof useStore> | null = null
function Probe() {
  latest = useStore()
  return null
}

let root: Root
let approveCalls = 0
let slowPoll: (() => void) | null = null
let polls = 0
const sessions: Array<DesktopSession | null> = []

beforeEach(() => {
  approveCalls = 0
  polls = 0
  slowPoll = null
  sessions.length = 0
  localStorage.setItem("gravitre.desktop.session", JSON.stringify(session))
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.includes("/approve")) {
      approveCalls++
      return json({ status: "approved" })
    }
    if (url.endsWith("/api/approvals")) {
      polls++
      if (polls === 1) return json({ approvals: [row("apr_1")] })
      await new Promise<void>((resolve) => (slowPoll = resolve))
      return json({ approvals: [row("apr_1"), row("apr_2")] })
    }
    return json({})
  }))
})

afterEach(async () => {
  await act(async () => root.unmount())
  vi.unstubAllGlobals()
  vi.useRealTimers()
  localStorage.clear()
  latest = null
})

describe("desktop sign-out", () => {
  it("never sends an approval still in its undo window, clears the stored session, and ignores late answers", async () => {
    root = createRoot(document.createElement("div"))
    await act(async () =>
      root.render(<StoreProvider session={session} onSession={(next) => sessions.push(next)}><Probe /></StoreProvider>))
    await vi.waitFor(() => expect(latest!.approvals.data.map((a) => a.id)).toEqual(["apr_1"]))

    vi.useFakeTimers({ shouldAdvanceTime: true })
    await act(async () => latest!.approveWithUndo(latest!.approvals.data[0]))
    // A background poll is in flight when the person signs out.
    const pollDone = act(async () => { void latest!.refresh("approvals") })
    await pollDone
    await act(async () => latest!.signOut())
    expect(sessions).toEqual([null])
    expect(localStorage.getItem("gravitre.desktop.session")).toBeNull()

    await act(async () => { await vi.advanceTimersByTimeAsync(APPROVAL_UNDO_MS + 50) })
    expect(approveCalls).toBe(0)

    expect(slowPoll, "the late poll was really in flight").toBeTypeOf("function")
    const before = latest!.approvals.data.map((a) => a.id)
    await act(async () => {
      slowPoll?.()
      await vi.advanceTimersByTimeAsync(20)
    })
    expect(latest!.approvals.data.map((a) => a.id)).toEqual(before)
    expect(latest!.notices).toEqual([])
    // Nothing tried again after sign-out.
    expect(approveCalls).toBe(0)
  })

  it("leaves nothing from this account for the next person: tray counts and unconfirmed decisions are cleared", async () => {
    markUnconfirmed(scopeKey("org_a", "production"), { id: "apr_9", title: "Refund order" })
    markUnconfirmed(jobScopeKey("org_b", "staging"), { id: "job_9", title: "Close the ticket" })
    localStorage.setItem("gravitre.desktop.prefs", JSON.stringify({ tray: true }))
    root = createRoot(document.createElement("div"))
    await act(async () =>
      root.render(<StoreProvider session={session} onSession={(next) => sessions.push(next)}><Probe /></StoreProvider>))
    await vi.waitFor(() => expect(latest!.approvals.data.map((a) => a.id)).toEqual(["apr_1"]))
    await vi.waitFor(() =>
      expect(invoked.some((c) => c.cmd === "set_tray_status" && (c.args as { approvals: number }).approvals === 1)).toBe(true))
    invoked.length = 0

    await act(async () => latest!.signOut())
    await vi.waitFor(() => expect(invoked.some((c) => c.cmd === "set_tray_status")).toBe(true))
    expect(invoked.filter((c) => c.cmd === "set_tray_status").at(-1)!.args).toMatchObject({ approvals: 0, running: null, progress: null })
    expect(listUnconfirmed(scopeKey("org_a", "production"))).toEqual([])
    expect(listUnconfirmed(jobScopeKey("org_b", "staging"))).toEqual([])
    expect(Object.keys(localStorage).filter((k) => k.startsWith("gravitre.desktop.unconfirmed:"))).toEqual([])
  })

  it("asks Core once to revoke this computer's session, only after it is gone locally, and signs out even if Core can't be reached", async () => {
    for (const answer of [() => new Response(null, { status: 204 }), () => { throw new TypeError("offline") }]) {
      localStorage.setItem("gravitre.desktop.session", JSON.stringify(session))
      const logouts: Array<{ auth: string | null; storedAtCall: string | null }> = []
      vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith("/api/auth/companion-logout")) {
          logouts.push({ auth: new Headers(init?.headers).get("authorization"), storedAtCall: localStorage.getItem("gravitre.desktop.session") })
          return answer()
        }
        return json({ approvals: [] })
      }))
      sessions.length = 0
      root = createRoot(document.createElement("div"))
      await act(async () =>
        root.render(<StoreProvider session={session} onSession={(next) => sessions.push(next)}><Probe /></StoreProvider>))
      await act(async () => latest!.signOut())
      await act(async () => latest!.signOut()) // a second click sends nothing more
      await act(async () => { await new Promise((r) => setTimeout(r, 10)) })
      expect(sessions).toEqual([null, null])
      expect(localStorage.getItem("gravitre.desktop.session")).toBeNull()
      expect(logouts).toEqual([{ auth: "Bearer t", storedAtCall: null }])
      await act(async () => root.unmount())
    }
    root = createRoot(document.createElement("div"))
  })
})
