// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { StoreProvider, useStore } from "../store"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const sessionA: DesktopSession = {
  accessToken: "t",
  refreshToken: "r",
  expiresAt: null,
  orgId: "org_a",
  environment: "production",
  apiBase: "https://api.gravitre.app",
  appBase: "https://gravitre.app",
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })
const row = (id: string, title: string) => ({ id, title, status: "pending", type: "workflow", created_at: new Date().toISOString() })

type Snapshot = ReturnType<typeof useStore>
let latest: Snapshot | null = null
function Probe() {
  latest = useStore()
  return null
}

afterEach(() => {
  vi.unstubAllGlobals()
  latest = null
  localStorage.clear()
})

describe("desktop store across a workspace switch (A→B)", () => {
  it("drops an approvals response for workspace A that lands after switching to B", async () => {
    let releaseA!: () => void
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      const org = new Headers(init?.headers).get("x-org-id")
      if (url.endsWith("/api/approvals")) {
        if (org === "org_a") {
          await new Promise<void>((r) => (releaseA = r))
          return json({ approvals: [row("apr_a", "A's approval")] })
        }
        return json({ approvals: [row("apr_b", "B's approval")] })
      }
      return json({})
    })
    vi.stubGlobal("fetch", fetchMock)

    const host = document.createElement("div")
    const root = createRoot(host)
    let session = sessionA
    const render = () =>
      root.render(
        <StoreProvider
          session={session}
          onSession={(next) => {
            if (next) session = next
            render()
          }}
        >
          <Probe />
        </StoreProvider>,
      )
    await act(async () => render())
    await vi.waitFor(() => expect(releaseA).toBeTypeOf("function"))

    await act(async () => latest!.switchWorkspace("org_b"))
    await vi.waitFor(() => expect(latest!.approvals.data.map((a) => a.id)).toEqual(["apr_b"]))

    // A's slow response arrives now. It must not replace B's queue.
    await act(async () => {
      releaseA()
      await new Promise((r) => setTimeout(r, 20))
    })
    expect(latest!.approvals.data.map((a) => a.id)).toEqual(["apr_b"])
    await act(async () => root.unmount())
  })
})
