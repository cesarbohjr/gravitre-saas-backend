// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { StoreProvider, useStore } from "../store"
import { Approvals } from "../views/Approvals"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const session: DesktopSession = { accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org_a", environment: "production", apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app" }
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })
const row = (id: string, title: string) => ({ id, title, status: "pending", type: "workflow", created_at: new Date().toISOString() })

let store: ReturnType<typeof useStore> | null = null
function Grab() {
  store = useStore()
  return null
}
afterEach(() => {
  vi.unstubAllGlobals()
  store = null
  localStorage.clear()
})

describe("Approvals opened from a link or notification", () => {
  it("says the approval is gone and never shows another one in its place", async () => {
    const posts: string[] = []
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (init?.method === "POST") posts.push(url)
        return url.endsWith("/api/approvals") ? json({ approvals: [row("apr_other", "Delete 40 tickets")] }) : json({})
      }),
    )
    const host = document.createElement("div")
    document.body.append(host)
    const root = createRoot(host)
    await act(async () =>
      root.render(
        <StoreProvider session={session} onSession={() => {}}>
          <Grab />
          <Approvals />
        </StoreProvider>,
      ),
    )
    await act(async () => store!.go({ view: "appr", select: "apr_gone" }))
    await vi.waitFor(() => expect(host.textContent).toContain("This approval isn’t waiting any more"))
    expect(host.querySelector('[aria-label="Approval detail"]')?.textContent).not.toContain("Delete 40 tickets")
    // The approve shortcut has nothing to act on.
    await act(async () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "a" })))
    expect(posts).toEqual([])
    const review = [...host.querySelectorAll("button")].find((b) => b.textContent?.startsWith("Review what’s waiting"))!
    await act(async () => review.click())
    expect(host.querySelector('[aria-label="Approval detail"]')?.textContent).toContain("Delete 40 tickets")
    await act(async () => root.unmount())
    host.remove()
  })
})
