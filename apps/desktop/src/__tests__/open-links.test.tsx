// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"
import { decideOpenLink, missingApproval, openLinkUrl, parseOpenLink, takeNativeTarget, NATIVE_TARGET_MS } from "../lib/open-links"
import type { DesktopSession } from "../lib/session"

const deepLink = vi.hoisted(() => ({ started: [] as string[], listener: null as null | ((urls: string[]) => void) }))
vi.mock("@tauri-apps/plugin-deep-link", () => ({
  getCurrent: async () => deepLink.started,
  onOpenUrl: async (fn: (urls: string[]) => void) => {
    deepLink.listener = fn
    return () => (deepLink.listener = null)
  },
}))

import { StoreProvider, useStore } from "../store"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

describe("gravitre://open links", () => {
  it("parses views, an id and a workspace, and nothing else", () => {
    expect(parseOpenLink("gravitre://open?view=appr&select=apr_1&org=org_b")).toEqual({ view: "appr", select: "apr_1", orgId: "org_b" })
    expect(parseOpenLink("gravitre://open?view=home")).toEqual({ view: "home", select: null, orgId: null })
    // Text and the microphone are never driven by a link.
    expect(parseOpenLink("gravitre://open?view=ask&ask=delete%20everything")).toEqual({ view: "ask", select: null, orgId: null })
    expect(parseOpenLink("gravitre://open?view=admin")).toBeNull()
    expect(parseOpenLink("gravitre://open?view=appr&select=<script>")).toBeNull()
    expect(parseOpenLink("gravitre://auth?access_token=t")).toBeNull()
    expect(parseOpenLink("https://open?view=appr")).toBeNull()
    expect(parseOpenLink("not a url")).toBeNull()
  })

  it("each build answers only its own scheme", () => {
    const qa = { scheme: "gravitre-qa" }
    expect(parseOpenLink("gravitre-qa://open?view=appr", qa)).toEqual({ view: "appr", select: null, orgId: null })
    expect(parseOpenLink("gravitre://open?view=appr", qa)).toBeNull()
    expect(parseOpenLink("gravitre-qa://open?view=appr")).toBeNull()
    expect(parseOpenLink(openLinkUrl({ view: "act", select: null }, "org_a", qa), qa)).toEqual({ view: "act", select: null, orgId: "org_a" })
  })

  it("round-trips a notification target", () => {
    expect(parseOpenLink(openLinkUrl({ view: "assign", select: "job:42" }, "org_a"))).toEqual({ view: "assign", select: "job:42", orgId: "org_a" })
  })

  it("never switches workspace by itself", () => {
    const orgs = [{ id: "org_a", name: "Acme" }, { id: "org_b", name: "Beta MSP" }]
    expect(decideOpenLink({ view: "appr", select: "x", orgId: "org_a" }, "org_a", orgs)).toEqual({ kind: "go", nav: { view: "appr", select: "x" } })
    expect(decideOpenLink({ view: "appr", select: "x", orgId: "org_b" }, "org_a", orgs)).toEqual({ kind: "confirm-switch", orgId: "org_b", name: "Beta MSP", nav: { view: "appr", select: "x" } })
    expect(decideOpenLink({ view: "appr", select: "x", orgId: "org_z" }, "org_a", orgs).kind).toBe("refuse")
    expect(decideOpenLink({ view: "appr", select: "x", orgId: "org_b" }, "org_a", null)).toEqual({ kind: "wait" })
  })

  it("opens an OS notification's target only soon after, and only in its workspace", () => {
    const t = { nav: { view: "appr" as const, select: "x" }, orgId: "org_a", at: 1000 }
    expect(takeNativeTarget(t, "org_a", 1000 + 5000)).toEqual({ view: "appr", select: "x" })
    expect(takeNativeTarget(t, "org_b", 1000 + 5000)).toBeNull()
    expect(takeNativeTarget(t, "org_a", 1000 + NATIVE_TARGET_MS + 1)).toBeNull()
    expect(takeNativeTarget(null, "org_a", 0)).toBeNull()
  })

  it("explains a missing approval instead of showing another", () => {
    expect(missingApproval("a", [{ id: "a" }], new Set(), [])).toBeNull()
    expect(missingApproval("a", [], new Set(["a"]), [])).toEqual({ kind: "holding" })
    expect(missingApproval("a", [], new Set(), [{ id: "a", status: "REJECTED" }])).toEqual({ kind: "decided", status: "rejected" })
    expect(missingApproval("a", [{ id: "b" }], new Set(), [])).toEqual({ kind: "gone" })
  })
})

const session: DesktopSession = {
  accessToken: "t",
  refreshToken: "r",
  expiresAt: null,
  orgId: "org_a",
  environment: "production",
  apiBase: "https://api.gravitre.app",
  appBase: "https://gravitre.app",
}
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })

type Snapshot = ReturnType<typeof useStore>
let latest: Snapshot | null = null
function Probe() {
  latest = useStore()
  return null
}

afterEach(() => {
  vi.unstubAllGlobals()
  latest = null
  deepLink.started = []
  deepLink.listener = null
  localStorage.clear()
})

describe("desktop store and open links", () => {
  it("asks before opening a link for another workspace, then opens it there", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) =>
        url.endsWith("/api/auth/me")
          ? json({ user_id: "u", email: "a@b.c", organizations: [{ id: "org_a", name: "Acme" }, { id: "org_b", name: "Beta MSP" }] })
          : json({}),
      ),
    )
    deepLink.started = ["gravitre://open?view=appr&select=apr_9&org=org_b"]
    const host = document.createElement("div")
    const root = createRoot(host)
    let current = session
    const render = () =>
      root.render(
        <StoreProvider session={current} onSession={(next) => { if (next) current = next; render() }}>
          <Probe />
        </StoreProvider>,
      )
    await act(async () => render())
    await vi.waitFor(() => expect(latest!.linkPrompt).toEqual({ orgId: "org_b", name: "Beta MSP", nav: { view: "appr", select: "apr_9" } }))
    expect(latest!.session.orgId).toBe("org_a")
    expect(latest!.nav.view).toBe("home")

    await act(async () => latest!.answerLinkPrompt(true))
    expect(latest!.session.orgId).toBe("org_b")
    expect(latest!.nav).toEqual({ view: "appr", select: "apr_9" })
    expect(latest!.linkPrompt).toBeNull()

    // A same-workspace link opens straight away.
    await act(async () => deepLink.listener?.(["gravitre://open?view=act"]))
    expect(latest!.nav.view).toBe("act")
    await act(async () => root.unmount())
  })

  it("stays put when the person declines", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (url.endsWith("/api/auth/me") ? json({ organizations: [{ id: "org_a", name: "Acme" }, { id: "org_b", name: "Beta" }] }) : json({}))))
    deepLink.started = ["gravitre://open?view=appr&select=apr_9&org=org_b"]
    const root = createRoot(document.createElement("div"))
    await act(async () => root.render(<StoreProvider session={session} onSession={() => {}}><Probe /></StoreProvider>))
    await vi.waitFor(() => expect(latest!.linkPrompt).not.toBeNull())
    await act(async () => latest!.answerLinkPrompt(false))
    expect(latest!.session.orgId).toBe("org_a")
    expect(latest!.nav.view).toBe("home")
    await act(async () => root.unmount())
  })

  // A link still waiting for Core's account answer lives with that signed-in session only. Signing out,
  // or Core ending the session, unmounts it (App renders the provider only with a session), so
  // the next account that signs in on this computer starts with no link from before.
  it("a link waiting when the session ends is not carried into the next account's session", async () => {
    let answerFirst: (r: Response) => void = () => {}
    let calls = 0
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (!url.endsWith("/api/auth/me")) return json({})
      calls++
      if (calls === 1) return new Promise<Response>((r) => { answerFirst = r })
      return json({ user_id: "u2", email: "other@example.com", organizations: [{ id: "org_a", name: "Acme" }, { id: "org_b", name: "Beta" }] })
    }))
    deepLink.started = ["gravitre://open?view=appr&select=apr_9&org=org_b"]
    const root = createRoot(document.createElement("div"))
    await act(async () => root.render(<StoreProvider session={session} onSession={() => {}}><Probe /></StoreProvider>))
    expect(latest!.linkPrompt).toBeNull()
    await act(async () => root.render(<></>))
    answerFirst(json({ user_id: "u1", email: "a@b.c", organizations: [{ id: "org_a", name: "Acme" }, { id: "org_b", name: "Beta" }] }))
    deepLink.started = []
    await act(async () => root.render(<StoreProvider session={{ ...session, accessToken: "t2" }} onSession={() => {}}><Probe /></StoreProvider>))
    await vi.waitFor(() => expect(calls).toBe(2))
    await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    expect(latest!.linkPrompt).toBeNull()
    expect(latest!.nav.view).toBe("home")
    expect(latest!.session.orgId).toBe("org_a")
    await act(async () => root.unmount())
  })
})
