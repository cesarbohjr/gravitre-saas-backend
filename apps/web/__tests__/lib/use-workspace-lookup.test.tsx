// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { afterEach, expect, it, vi } from "vitest"

import { NoWorkspace } from "@/components/gravitre/no-workspace"
import { useWorkspaceLookup } from "@/lib/use-workspace-lookup"

const ensure = vi.hoisted(() => vi.fn())
vi.mock("@/lib/org-context", () => ({ ensureSelectedOrg: ensure, getQuickOrgId: () => null }))
vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)

function Page({ userId }: { userId?: string }) {
  const { orgId, retry } = useWorkspaceLookup(userId)
  return orgId === null ? <NoWorkspace onRetry={retry} /> : <p>{orgId ?? "Loading"}</p>
}
afterEach(() => ensure.mockReset())

it("says no workspace was found instead of loading for ever, and asks afresh on Try again", async () => {
  const host = document.createElement("div")
  const root = createRoot(host)
  await act(async () => root.render(<Page />))
  expect(host.textContent).toBe("Loading")
  expect(ensure).not.toHaveBeenCalled()

  ensure.mockResolvedValueOnce(null)
  await act(async () => root.render(<Page userId="u1" />))
  expect(host.textContent).toContain("No workspace found")
  expect(ensure).toHaveBeenLastCalledWith(false)

  ensure.mockResolvedValueOnce("org-1")
  await act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent === "Try again")!.click())
  expect(ensure).toHaveBeenLastCalledWith(true)
  expect(host.textContent).toBe("org-1")
  await act(async () => root.unmount())
})
