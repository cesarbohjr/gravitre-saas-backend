// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({
  swr: {} as Record<string, { data?: unknown; error?: Error }>,
  queueKeys: [] as string[],
  admin: { isAdmin: true, isWorkspaceAdmin: true, loading: false },
  mutate: vi.fn(),
  apiFetch: vi.fn(),
  updateApprovalRules: vi.fn(),
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  toastWarning: vi.fn(),
  toastDismiss: vi.fn(),
  approve: vi.fn(),
  reject: vi.fn(),
  toastInfo: vi.fn(),
  toastApproval: vi.fn(() => "approval-toast"),
}))

vi.mock("swr", () => ({
  default: (key: string | readonly unknown[] | null) => {
    if (Array.isArray(key)) {
      const scopedKey = String(key[0]) + ":" + String(key[2])
      mocks.queueKeys.push(scopedKey)
      return { ...(mocks.swr[scopedKey] ?? mocks.swr[String(key[0])] ?? {}), mutate: mocks.mutate }
    }
    return { ...(typeof key === "string" ? mocks.swr[key] ?? {} : {}), mutate: mocks.mutate }
  },
  useSWRConfig: () => ({ mutate: vi.fn() }),
}))
vi.mock("sonner", () => ({ toast: { success: mocks.toastSuccess, error: mocks.toastError, warning: mocks.toastWarning, info: mocks.toastInfo, dismiss: mocks.toastDismiss } }))
vi.mock("@/components/trust-safety/overlays/toast", () => ({
  toast: { success: mocks.toastSuccess, error: mocks.toastError, warning: mocks.toastWarning, info: mocks.toastInfo, dismiss: mocks.toastDismiss, approval: mocks.toastApproval },
}))
vi.mock("@/lib/fetcher", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/fetcher")>()), apiFetch: mocks.apiFetch, fetcher: vi.fn() }))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: { id: "u1" } }) }))
vi.mock("@/lib/use-org-admin", () => ({ useOrgAdmin: () => mocks.admin }))
vi.mock("@/lib/api", () => ({
  approvalsApi: { approve: mocks.approve, reject: mocks.reject },
  settingsApi: { updateApprovalRules: mocks.updateApprovalRules },
}))
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock("next/link", () => ({ default: ({ children, href, ...rest }: { children: React.ReactNode; href: string }) => <a href={href} {...rest}>{children}</a> }))

import { TrustSafetyApprovals } from "@/components/trust-safety/trust-safety-approvals"
import { usePolicyState } from "@/components/trust-safety/trust-safety-policies"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const _rules = { customerEmailApproval: true, twoApprovalsHighRisk: false, autoApproveReadOnly: false, escalatePastDue: false, sla: "4h", slaMinutes: 240 }

let root: Root
let container: HTMLDivElement

function Approvals() {
  const policy = usePolicyState()
  return <TrustSafetyApprovals policy={policy} onViewPast={() => {}} onViewPolicies={() => {}} />
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.queueKeys.length = 0
  localStorage.removeItem("gravitre:selectedEnvironment")
  localStorage.setItem("gravitre:selectedOrg", JSON.stringify({ id: "workspace-a", name: "Workspace A" }))
  mocks.mutate.mockResolvedValue(undefined)
  mocks.admin = { isAdmin: true, isWorkspaceAdmin: true, loading: false }
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
})

afterEach(() => {
  act(() => root.unmount())
  container.remove()
  localStorage.removeItem("gravitre:selectedOrg")
  localStorage.removeItem("gravitre:selectedEnvironment")
})


/**
 * The Trust & Safety decision queue follows the same rule as the Approvals page: a decision that
 * got no answer from Core may or may not have gone through. It is said in place, focus moves to
 * it, no second Approve or Reject is offered and nothing is retried. A refusal Core answered stays
 * a refusal.
 */
const coreError = (status: number, message: string) =>
  Object.assign(new Error(message), { name: "ApiRequestError", status })
const lostConnection = () => new TypeError("Failed to fetch")

function rowButtons() {
  const buttons = [...container.querySelectorAll<HTMLButtonElement>(".ts-sec button")]
  return {
    approve: buttons.find((b) => b.textContent?.trim() === "Approve")!,
    reject: buttons.find((b) => b.textContent?.trim() === "Reject")!,
  }
}
const notice = () =>
  [...container.querySelectorAll('[role="status"]')].find((n) => n.textContent?.includes("didn't get an answer"))

function renderQueue() {
  mocks.swr = { "/api/approvals": { data: { approvals: [{ id: "p", title: "Review request", status: "pending" }] } } }
  act(() => root.render(<Approvals />))
}

describe("Trust & Safety queue: an unconfirmed decision", () => {
  it.each([
    ["a 504", () => coreError(504, "Upstream timed out")],
    ["a lost connection", lostConnection],
  ])("after %s on Approve: said in place, focus moved, no second Approve or Reject, no retry", async (_label, failure) => {
    mocks.approve.mockRejectedValue(failure())
    renderQueue()
    await act(async () => rowButtons().approve.click())
    expect(mocks.approve).toHaveBeenCalledTimes(1)

    const status = notice()
    expect(status?.textContent).toContain("may or may not have gone through")
    expect(document.activeElement).toBe(status)
    expect(rowButtons().approve.disabled).toBe(true)
    expect(rowButtons().reject.disabled).toBe(true)
    await act(async () => rowButtons().approve.click())
    expect(mocks.approve).toHaveBeenCalledTimes(1)
    // Nothing claims it failed or succeeded.
    expect(mocks.toastError).not.toHaveBeenCalled()
    expect(mocks.toastSuccess).not.toHaveBeenCalled()
  })

  it("after a 504 on Reject: the dialog closes, the same notice shows and nothing is offered again", async () => {
    mocks.reject.mockRejectedValue(coreError(504, "Upstream timed out"))
    renderQueue()
    await act(async () => rowButtons().reject.click())
    const reason = document.querySelector<HTMLTextAreaElement>("#ts-reject-reason")!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(reason, "Wrong contact")
      reason.dispatchEvent(new Event("input", { bubbles: true }))
    })
    const confirm = [...document.querySelectorAll<HTMLButtonElement>(".tso-btn.danger")].find((b) => b.textContent?.trim() === "Reject")!
    await act(async () => confirm.click())
    expect(mocks.reject).toHaveBeenCalledTimes(1)
    expect(document.querySelector("#ts-reject-reason")).toBeNull()
    expect(notice()).toBeDefined()
    expect(rowButtons().approve.disabled).toBe(true)
    expect(rowButtons().reject.disabled).toBe(true)
    expect(mocks.toastError).not.toHaveBeenCalled()
  })

  it("control: a refusal Core answered stays a refusal and the controls stay", async () => {
    mocks.approve.mockRejectedValue(coreError(403, "You can't approve this request"))
    renderQueue()
    await act(async () => rowButtons().approve.click())
    expect(mocks.toastError).toHaveBeenCalledWith("You can't approve this request")
    expect(notice()).toBeUndefined()
    expect(rowButtons().approve.disabled).toBe(false)
  })
})

it("the Approve in a new-request toast created before the unconfirmed decision sends nothing", async () => {
  mocks.swr = { "/api/approvals": { data: { approvals: [] } } }
  act(() => root.render(<Approvals />))
  mocks.swr = { "/api/approvals": { data: { approvals: [{ id: "p", title: "Review request", status: "pending" }] } } }
  act(() => root.render(<Approvals />))
  const toastAction = mocks.toastApproval.mock.calls.at(-1)?.[1]?.action as { onClick: () => void } | undefined
  expect(toastAction).toBeDefined()

  mocks.approve.mockRejectedValue(coreError(504, "Upstream timed out"))
  await act(async () => rowButtons().approve.click())
  expect(notice()).toBeDefined()
  await act(async () => toastAction!.onClick())
  expect(mocks.approve).toHaveBeenCalledTimes(1)
})

it("a failed queue refresh after Core accepted the decision is not called unconfirmed", async () => {
  mocks.approve.mockResolvedValue({ approval_status: "approved", status: "approved" })
  mocks.mutate.mockRejectedValue(new TypeError("Failed to fetch"))
  renderQueue()
  await act(async () => rowButtons().approve.click())
  expect(mocks.approve).toHaveBeenCalledTimes(1)
  expect(notice()).toBeUndefined()
  expect(mocks.toastInfo).toHaveBeenCalledWith("Approval recorded", expect.anything())
})
