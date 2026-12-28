// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { SWRConfig } from "swr"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({
  fetcher: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}))
const scope = vi.hoisted(() => ({ orgId: "org-a", environment: "production", isCurrent: () => true }))

vi.mock("@/components/connectors/overlays/toast", () => ({ toast: mocks.toast }))
vi.mock("@/lib/fetcher", () => ({ fetcher: mocks.fetcher }))
vi.mock("@/lib/use-approval-workspace", () => ({
  useApprovalWorkspace: () => ({ identity: { userId: "u1", workspace: '["org-a","production"]', key: "k" }, loading: false, signedIn: true }),
  useActiveWorkspaceScope: () => ({ scope, isCurrent: scope.isCurrent }),
}))

import { FreshserviceTriggersPanel } from "@/components/connectors/freshservice-triggers-panel"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/**
 * Saving Freshservice triggers is an admin write. It goes through the signed-in client pinned to the
 * workspace the panel was opened in (bare fetch sent no bearer token or workspace headers), and a failure
 * is said in fixed or Core-extracted words, never the raw response body.
 */
const URL_ = "/api/connectors/c1/freshservice-triggers"
const loaded = {
  triggers: [{ id: "t1", event: "ticket.updated", workflow_id: "wf-1", active: true }],
  setup: { inbound_url: "https://x/in", webhook_secret: "s", secret_header: "X-Secret", sample_payload: {} },
}
const httpError = (status: number, message: string) => Object.assign(new Error(message), { name: "ApiError", status })
const rawBody = "<html><body>Traceback (most recent call last): secret=abc</body></html>"

let root: Root
let container: HTMLDivElement
const fetchSpy = vi.fn()

beforeEach(() => {
  vi.clearAllMocks()
  fetchSpy.mockResolvedValue(new Response(rawBody, { status: 500 }))
  vi.stubGlobal("fetch", fetchSpy)
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
})
afterEach(() => {
  act(() => root.unmount())
  container.remove()
  vi.unstubAllGlobals()
})

async function renderLoaded() {
  mocks.fetcher.mockResolvedValue(loaded)
  await act(async () => root.render(
    <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}>
      <FreshserviceTriggersPanel connectorId="c1" />
    </SWRConfig>,
  ))
  await act(async () => {})
}
const saveButton = () => [...container.querySelectorAll("button")].find((b) => b.textContent === "Save triggers")!

describe("Freshservice triggers save", () => {
  it("reads and saves through the signed-in client pinned to the workspace", async () => {
    await renderLoaded()
    expect(mocks.fetcher).toHaveBeenCalledWith(URL_, expect.objectContaining({ workspaceScope: scope }))
    await act(async () => saveButton().click())
    expect(fetchSpy).not.toHaveBeenCalled()
    const put = mocks.fetcher.mock.calls.find((c) => c[1]?.method === "PUT")!
    expect(put[0]).toBe(URL_)
    expect(put[1]).toEqual(expect.objectContaining({ method: "PUT", workspaceScope: scope }))
    expect(JSON.parse(put[1].body)).toEqual({ triggers: loaded.triggers })
    expect(mocks.toast.success).toHaveBeenCalledWith("Freshservice triggers saved")
  })

  it("never shows the raw response body when the server fails", async () => {
    await renderLoaded()
    mocks.fetcher.mockImplementation(async (_u: unknown, init?: { method?: string }) => {
      if (init?.method === "PUT") throw httpError(500, rawBody)
      return loaded
    })
    await act(async () => saveButton().click())
    expect(mocks.toast.error).toHaveBeenCalledTimes(1)
    const shown = String(mocks.toast.error.mock.calls[0][0])
    expect(shown).not.toContain("Traceback")
    expect(shown).toMatch(/didn't confirm/)
    expect(shown).toMatch(/replaces the whole list/)
  })

  it("keeps Core's own refusal for a 4xx answer", async () => {
    await renderLoaded()
    mocks.fetcher.mockImplementation(async (_u: unknown, init?: { method?: string }) => {
      if (init?.method === "PUT") throw httpError(400, "Unknown workflow for this organization")
      return loaded
    })
    await act(async () => saveButton().click())
    expect(mocks.toast.error).toHaveBeenCalledWith("Unknown workflow for this organization")
  })

  it("says no answer, not a failure, when the request got no reply", async () => {
    await renderLoaded()
    mocks.fetcher.mockImplementation(async (_u: unknown, init?: { method?: string }) => {
      if (init?.method === "PUT") throw new TypeError("Failed to fetch")
      return loaded
    })
    await act(async () => saveButton().click())
    const shown = String(mocks.toast.error.mock.calls[0][0])
    expect(shown).toMatch(/No answer from the server/)
    expect(shown).not.toContain("Failed to fetch")
  })

  it("says nothing was saved when the workspace changed before sending", async () => {
    await renderLoaded()
    mocks.fetcher.mockImplementation(async (_u: unknown, init?: { method?: string }) => {
      if (init?.method === "PUT") throw Object.assign(new Error("Your workspace or environment changed. Review the request again."), { name: "WorkspaceChangedError", sent: false })
      return loaded
    })
    await act(async () => saveButton().click())
    expect(mocks.toast.error).toHaveBeenCalledWith("Your workspace or environment changed, so the triggers weren't saved.")
  })
})

it("is not placed on any page during the pilot", async () => {
  const { readFileSync, readdirSync } = await import("node:fs")
  const pages = readdirSync("app", { recursive: true, encoding: "utf8" }).filter((file) => file.endsWith(".tsx"))
  expect(pages.length).toBeGreaterThan(50)
  expect(pages.filter((file) => readFileSync(`app/${file}`, "utf8").includes("FreshserviceTriggersPanel"))).toEqual([])
})
