// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { APPROVAL_UNCONFIRMED } from "../lib/receipt"
import { jobScopeKey, listUnconfirmed } from "../lib/recovery"
import { StoreProvider, useStore } from "../store"
import { Assignments } from "../views/Assignments"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const session: DesktopSession = {
  accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org_a", environment: "production",
  apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app",
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })
const job = (status: string, waiting: boolean) => ({
  jobId: "job_1",
  kind: "agent",
  status,
  error: null,
  createdAt: new Date().toISOString(),
  finishedAt: null,
  result: { action_title: "Update the renewal quote", requires_approval: waiting },
})

let latest: ReturnType<typeof useStore> | null = null
function Probe() {
  latest = useStore()
  return null
}

let root: Root
let host: HTMLDivElement
let state: { jobs: unknown[]; decide: () => Promise<Response> }
let decideCalls: string[] = []

async function mount() {
  host = document.createElement("div")
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () =>
    root.render(
      <StoreProvider session={session} onSession={() => {}}>
        <Probe />
        <Assignments />
      </StoreProvider>,
    ),
  )
  await vi.waitFor(() => expect(latest!.assignments.data.length).toBe(1))
}

const toastTexts = () => latest!.toasts.map((t) => t.text)
const button = (name: string) =>
  [...host.querySelectorAll("button")].find((b) => b.textContent?.trim() === name) as HTMLButtonElement | undefined

async function click(name: string) {
  const b = button(name)
  expect(b, `button ${name}`).toBeTruthy()
  await act(async () => b!.click())
}

beforeEach(() => {
  decideCalls = []
  state = { jobs: [job("completed", true)], decide: async () => json({ ok: true }) }
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (/\/api\/agent-jobs\/[^/]+\/(approve|reject|pause)/.test(url)) {
      decideCalls.push(url.split("/").pop() || "")
      return state.decide()
    }
    if (url.includes("/api/agent-jobs")) return json({ jobs: state.jobs })
    return json({})
  }))
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  localStorage.clear()
  latest = null
})

describe("desktop assignment decisions without a confirmed answer", () => {
  it("doesn't send an approval while offline, and says nothing changed", async () => {
    await mount()
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false)
    await click("Approve")
    expect(decideCalls).toEqual([])
    expect(toastTexts()).toContain("You're offline, so the approval for Update the renewal quote wasn't sent. Nothing changed.")
    expect(listUnconfirmed(jobScopeKey("org_a", "production"))).toEqual([])
  })

  it("keeps a timed-out approval as unconfirmed, sends it once, and doesn't call it done or failed", async () => {
    await mount()
    state.decide = async () => json({ detail: "upstream timeout" }, 504)
    await click("Approve")
    await vi.waitFor(() => expect(toastTexts()).toContain(APPROVAL_UNCONFIRMED))
    expect(decideCalls).toEqual(["approve"])
    expect(toastTexts().some((t) => t.startsWith("Approved:"))).toBe(false)
    expect(listUnconfirmed(jobScopeKey("org_a", "production")).map((e) => e.id)).toEqual(["job_1"])
    // Core's list after the attempt still shows it waiting: said once, and the decision is not resent.
    await vi.waitFor(() =>
      expect(toastTexts()).toContain(
        "Update the renewal quote still shows as waiting. Gravitre couldn't confirm your earlier decision, so check it before deciding again.",
      ),
    )
    expect(host.textContent).toContain("Gravitre couldn't confirm your earlier decision. Check this assignment before deciding again.")
    expect(decideCalls).toEqual(["approve"])
  })

  it("settles an unconfirmed decision from Core's list, reporting Core's status rather than claiming it", async () => {
    await mount()
    state.decide = async () => {
      throw new TypeError("Failed to fetch")
    }
    await click("Approve")
    await vi.waitFor(() => expect(toastTexts()).toContain(APPROVAL_UNCONFIRMED))
    state.jobs = [job("running", false)]
    await act(async () => latest!.refresh("assignments"))
    expect(toastTexts()).toContain("Update the renewal quote is no longer waiting for a decision: Core shows it as running.")
    expect(listUnconfirmed(jobScopeKey("org_a", "production"))).toEqual([])
  })

  it("shows Core's refusal and records nothing as unconfirmed", async () => {
    await mount()
    state.decide = async () => json({ detail: "Approver role required" }, 403)
    await click("Approve")
    await vi.waitFor(() => expect(toastTexts().some((t) => t.includes("Approver role required"))).toBe(true))
    expect(listUnconfirmed(jobScopeKey("org_a", "production"))).toEqual([])
  })

  it("keeps assignment and approval recovery separate per workspace", () => {
    expect(jobScopeKey("org_a", "production")).not.toBe(jobScopeKey("org_b", "production"))
    expect(jobScopeKey("org_a", "production")).not.toBe(jobScopeKey("org_a", "staging"))
  })
})

describe("releasing a held decision", () => {
  it("only the explicit release clears one entry, and leaves the others held", async () => {
    const { markUnconfirmed, releaseUnconfirmed, isUnconfirmed, scopeKey } = await import("../lib/recovery")
    localStorage.clear()
    const key = scopeKey("org-r", "production")
    markUnconfirmed(key, { id: "a", title: "A" })
    markUnconfirmed(key, { id: "b", title: "B" })
    releaseUnconfirmed(key, "a")
    expect(isUnconfirmed(key, "a")).toBe(false)
    expect(isUnconfirmed(key, "b")).toBe(true)
  })
})
