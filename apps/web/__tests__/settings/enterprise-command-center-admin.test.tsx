// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

/**
 * Core (032591ae) requires `require_admin` (org owner/admin or platform admin) for scan, dismiss
 * and health snapshots. Reading the command center stays open. Local fixture data only.
 */
const mocks = vi.hoisted(() => ({
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
  revalidateOrgRole: vi.fn(async () => undefined),
  scan: vi.fn(),
  snapshot: vi.fn(),
  dismiss: vi.fn(),
}))
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock("next/link", () => ({ default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a> }))
vi.mock("@/components/agents/overlays/toast", () => ({
  toast: { success: mocks.toastSuccess, error: mocks.toastError, message: vi.fn() },
}))
vi.mock("@/lib/use-org-admin", () => ({ revalidateOrgRole: mocks.revalidateOrgRole }))
vi.mock("@/lib/api", () => ({
  ApiRequestError: class ApiRequestError extends Error {
    constructor(message: string, public status: number, public payload: unknown) {
      super(message)
    }
  },
  enterpriseApi: {
    scanIntegrationSuggestions: mocks.scan,
    recordIntegrationHealthSnapshot: mocks.snapshot,
    dismissIntegrationSuggestion: mocks.dismiss,
  },
  workflowsApi: {},
}))
vi.mock("@/components/enterprise/apply-suggestion-result-sheet", () => ({ ApplySuggestionResultSheet: () => null }))
vi.mock("swr", () => ({
  default: (key: string) => {
    const mutate = vi.fn(async () => undefined)
    if (key === "enterprise-integration-health") return { data: undefined, isLoading: true, mutate }
    if (key === "enterprise-integration-health-history") return { data: { snapshots: [] }, mutate }
    if (key === "enterprise-integration-suggestions") {
      return {
        data: {
          suggestions: [
            { id: "rec-1", title: "Connect your helpdesk", message: "Tickets mention it.", priority: 1, suggestionType: "connect_connector", connectorType: "zendesk" },
          ],
        },
        mutate,
      }
    }
    return { data: { alerts: [] }, mutate }
  },
}))

import { EnterpriseCommandCenter } from "@/components/settings/enterprise-command-center"
import { ApiRequestError } from "@/lib/api"

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
let root: Root | undefined
let container: HTMLDivElement
beforeEach(() => vi.clearAllMocks())
afterEach(async () => {
  if (root) await act(async () => root?.unmount())
  root = undefined
  container?.remove()
})
async function render(canMaintain?: boolean) {
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
  await act(async () => root?.render(<EnterpriseCommandCenter canMaintain={canMaintain} />))
}
const button = (label: string) =>
  [...container.querySelectorAll("button")].find((node) => node.textContent?.trim() === label) ?? null

describe("enterprise command center admin-only maintenance", () => {
  it("lets members read but offers no scan, dismiss or snapshot", async () => {
    await render()
    expect(container.textContent).toContain("Connect your helpdesk")
    expect(button("Apply")).not.toBeNull()
    expect(button("Record snapshot")).toBeNull()
    expect(button("Scan audit data")).toBeNull()
    expect(button("Dismiss")).toBeNull()
  })

  it("offers the three controls to a server-confirmed workspace admin", async () => {
    await render(true)
    expect(button("Record snapshot")).not.toBeNull()
    expect(button("Scan audit data")).not.toBeNull()
    expect(button("Dismiss")).not.toBeNull()
  })

  it("reports a 403 as lost admin access, re-reads the role, and never retries", async () => {
    mocks.scan.mockRejectedValue(new ApiRequestError("Admin role required", 403, {}))
    mocks.snapshot.mockRejectedValue(new ApiRequestError("Admin role required", 403, {}))
    mocks.dismiss.mockRejectedValue(new ApiRequestError("Admin role required", 403, {}))
    await render(true)
    for (const label of ["Scan audit data", "Record snapshot", "Dismiss"]) {
      await act(async () => button(label)!.click())
    }
    expect(mocks.toastError).toHaveBeenCalledTimes(3)
    for (const call of mocks.toastError.mock.calls) {
      expect(call[0]).toBe("Only workspace admins can do this. Your access may have changed.")
    }
    expect(mocks.revalidateOrgRole).toHaveBeenCalledTimes(3)
    expect(mocks.scan).toHaveBeenCalledTimes(1)
    expect(mocks.snapshot).toHaveBeenCalledTimes(1)
    expect(mocks.dismiss).toHaveBeenCalledTimes(1)
    expect(mocks.toastSuccess).not.toHaveBeenCalled()
  })

  it("keeps the general message for other failures", async () => {
    mocks.scan.mockRejectedValue(new ApiRequestError("Server error", 500, {}))
    await render(true)
    await act(async () => button("Scan audit data")!.click())
    expect(mocks.toastError).toHaveBeenCalledWith("Could not scan audit data")
    expect(mocks.revalidateOrgRole).not.toHaveBeenCalled()
  })
})
