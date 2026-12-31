// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot } from "react-dom/client"
import { beforeEach, describe, expect, it, vi } from "vitest"
import ApprovalsPage from "@/app/(app)/approvals/page"
import { buildDecisions, type AiNativeData } from "@/components/home/v3/ai-native-view"
import { pausedRuns, waitingDecisions } from "@/lib/paused-runs"

const state = vi.hoisted(() => ({ answer: {} as Record<string, unknown> }))
vi.mock("next/navigation", () => {
  const params = new URLSearchParams()
  return { useSearchParams: () => params, usePathname: () => "/approvals", useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }
})
vi.mock("swr", () => ({
  useSWRConfig: () => ({ mutate: vi.fn() }),
  default: (key: unknown) => ({
    data: Array.isArray(key) && key[0] === "/api/approvals" ? state.answer : { approvals: [] },
    mutate: vi.fn(),
    isValidating: false,
  }),
}))
vi.mock("@/lib/api", () => ({ approvalsApi: { approve: vi.fn(), reject: vi.fn() } }))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: { id: "u" } }) }))
vi.mock("@/lib/use-org-admin", () => ({ useOrgAdmin: () => ({ isAdmin: true, isWorkspaceAdmin: true, loading: false }) }))
vi.mock("@/components/gravitre/app-shell", () => ({ AppShell: ({ children }: { children: React.ReactNode }) => <main>{children}</main> }))
vi.mock("@/components/gravitre/ai-workspace-provider", () => ({ usePublishGravitreAISelection: vi.fn() }))
vi.mock("@/components/intelligence/ask-gravitre-summon-button", () => ({ AskGravitreSummonButton: () => null }))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const paused = { run_id: "run-1", name: "Weekly report", step: "Manager check", started_at: "2026-12-31T01:00:00Z", goal_id: null }
beforeEach(() => localStorage.setItem("gravitre:selectedOrg", JSON.stringify({ id: "w", name: "W" })))

async function shown(answer: Record<string, unknown>, look: (host: HTMLElement) => void) {
  state.answer = answer
  const host = document.createElement("div"); document.body.append(host); const root = createRoot(host)
  try { await act(async () => root.render(<ApprovalsPage />)); look(host) } finally { act(() => root.unmount()); host.remove() }
}

describe("runs stopped partway", () => {
  it("are listed with the way to decide, never with an Approve button", () =>
    shown({ approvals: [], paused_runs: [paused] }, (host) => {
      const row = host.querySelector<HTMLAnchorElement>("[data-paused-run]")
      expect(row?.getAttribute("href")).toBe("/runs/run-1")
      expect(row?.textContent).toContain("Weekly report")
      expect(row?.textContent).toContain("Manager check")
      expect(host.textContent).toContain("1 run has stopped partway for a decision.")
      expect(host.textContent).not.toContain("Nothing to approve")
      expect(host.textContent).not.toContain("Nothing is waiting")
      expect(host.querySelector('[data-review-cta="approve"]')).toBeNull()
    }))
  it("leave the empty page as it was when there are none", () =>
    shown({ approvals: [] }, (host) => {
      expect(host.textContent).toContain("Nothing to approve")
      expect(host.querySelector("[data-paused-run]")).toBeNull()
    }))
  it("count as waiting, and a malformed answer counts as nothing", () => {
    expect(waitingDecisions({ approvals: [{ status: "pending" }, { status: "approved" }], paused_runs: [paused] })).toBe(2)
    expect(waitingDecisions(undefined)).toBe(0)
    expect(pausedRuns({ paused_runs: [null, { name: "no id" }, "x"] })).toEqual([])
  })
  it("are on Home as something to open, not to approve there", () => {
    const [decision] = buildDecisions({ approvals: [], assignments: [], pausedRuns: pausedRuns({ paused_runs: [paused] }) } as unknown as AiNativeData)
    expect(decision).toMatchObject({ title: "Weekly report", reviewHref: "/runs/run-1", canApprove: false })
  })
})
