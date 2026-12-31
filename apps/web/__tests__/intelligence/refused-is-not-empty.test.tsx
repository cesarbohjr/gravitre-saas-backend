/** @vitest-environment jsdom */
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { SWRConfig } from "swr"
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest"
import { toast } from "@/components/intelligence/overlays/toast"
import { ApiError } from "@/lib/fetcher"

const api = vi.hoisted(() => ({ relationships: vi.fn(), knowledgeNodes: vi.fn(), knowledgeGraph: vi.fn() }))
vi.mock("@/lib/api", async (original) => ({ ...(await original<typeof import("@/lib/api")>()), intelligenceApi: api }))

import { RelationshipsWorkspace } from "@/components/intelligence/relationships/relationships-workspace"

let root: Root
let page: HTMLElement
const show = async () => {
  page = document.body.appendChild(document.createElement("div"))
  root = createRoot(page)
  await act(async () => {
    root.render(
      <SWRConfig value={{ provider: () => new Map(), shouldRetryOnError: false }}>
        <RelationshipsWorkspace data={undefined} isLoading={false} enabled viewMode="table" />
      </SWRConfig>,
    )
  })
  await act(async () => { await new Promise((done) => setTimeout(done, 50)) })
  return page.textContent ?? ""
}

beforeAll(() => { (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true })
afterEach(async () => { await act(async () => root.unmount()); page.remove() })

describe("what Gravitre knows, when it can't be read", () => {
  it("tells a member it is for admins, and never that there is nothing", async () => {
    for (const call of Object.values(api)) call.mockRejectedValue(new ApiError("Admin role required", 403))
    const text = await show()
    expect(text).toContain("Only workspace admins can see this")
    expect(text).not.toMatch(/Nothing here yet|Try again/)
  })

  it("offers another try after a failure", async () => {
    for (const call of Object.values(api)) call.mockRejectedValue(new ApiError("Unavailable", 503))
    const text = await show()
    expect(text).toContain("Try again")
    expect(text).not.toMatch(/Nothing here yet|Only workspace admins/)
  })

  it("says there is nothing only when the answer was empty", async () => {
    api.relationships.mockResolvedValue({ relationships: [] })
    api.knowledgeNodes.mockResolvedValue({ nodes: [], primaryNodeTypes: [] })
    api.knowledgeGraph.mockResolvedValue({})
    expect(await show()).toContain("Nothing here yet")
  })

  it("keeps the links it has when the archived ones can't be read", async () => {
    api.relationships.mockImplementation(({ includeArchived }: { includeArchived: boolean }) =>
      includeArchived
        ? Promise.reject(new ApiError("Unavailable", 503))
        : Promise.resolve({ relationships: [{ id: "r1", source_type: "customer", source_id: "Acme", target_type: "product", target_id: "Desk", relationship_type: "uses" }] }),
    )
    api.knowledgeNodes.mockResolvedValue({ nodes: [], primaryNodeTypes: [] })
    api.knowledgeGraph.mockResolvedValue({})
    const before = await show()
    expect(before).toContain("1 link")
    const press = (label: RegExp, within: string) => act(async () => {
      [...document.querySelectorAll<HTMLElement>(within)].find((e) => label.test(e.textContent ?? ""))!.click()
    })
    const told = vi.spyOn(toast, "error")
    const showArchived = async () => {
      await act(async () => {
        page.querySelector('[aria-label="More filters"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }))
      })
      await press(/Show archived/, "[role=menuitemcheckbox]")
      await act(async () => { await new Promise((done) => setTimeout(done, 50)) })
    }
    await showArchived()
    expect(api.relationships).toHaveBeenCalledWith(expect.objectContaining({ includeArchived: true }))
    expect(page.textContent).toContain("1 link")
    expect(page.textContent).not.toContain("Try again")
    expect(told).toHaveBeenCalledTimes(1)

    // It works the next time: the old failure must not speak for the new answer.
    api.relationships.mockResolvedValue({ relationships: ["r1", "r2"].map((id) => ({ id, source_type: "customer", source_id: id, target_type: "product", target_id: "Desk", relationship_type: "uses", archived_at: id === "r2" ? "2026-01-01" : null })) })
    await showArchived()
    expect(page.textContent).toContain("2 links")
    expect(told).toHaveBeenCalledTimes(1)
  })
})
