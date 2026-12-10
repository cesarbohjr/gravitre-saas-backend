import { beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError, DesktopSessionChangedError, SignedOutError } from "@companion/api"
import { APPROVAL_UNCONFIRMED } from "@companion/receipt"
import { isUnconfirmed, scopeKey } from "@companion/recovery"
import type { Approval } from "@web/components/approvals/decision-queue/model"
import { decide, HELD, OFFLINE_DECISIONS } from "../lib/decide"
import { allowApprove } from "./helpers/lock"

const scope = scopeKey("org-1", "production")
const approval = { id: "ap-1", title: "Send renewal email", status: "pending" } as unknown as Approval

function api(approveImpl: () => Promise<Record<string, unknown>> = async () => ({ success: true })) {
  return { approve: vi.fn(approveImpl), reject: vi.fn(async () => {}) }
}
const run = (a: ReturnType<typeof api>, over: Partial<Parameters<typeof decide>[0]> = {}) =>
  decide({ api: a, scope, approval, decision: "approve", online: true, stillCurrent: () => true, confirmApprove: allowApprove, ...over })

beforeEach(() => localStorage.clear())

describe("mobile approval decisions", () => {
  it("sends nothing while offline and queues nothing", async () => {
    const a = api()
    const r = await run(a, { online: false })
    expect(r.text).toBe(OFFLINE_DECISIONS)
    expect(a.approve).not.toHaveBeenCalled()
    expect(isUnconfirmed(scope, approval.id)).toBe(false)
  })

  it("holds a decision whose answer never came back, and does not send it twice", async () => {
    const a = api(async () => { throw new TypeError("Load failed") })
    const first = await run(a)
    expect(first).toMatchObject({ tone: "error", text: APPROVAL_UNCONFIRMED, held: true })
    expect(isUnconfirmed(scope, approval.id)).toBe(true)
    const second = await run(a)
    expect(second.text).toBe(HELD)
    expect(a.approve).toHaveBeenCalledTimes(1)
  })

  it("holds a 5xx too: Core may have applied it", async () => {
    const a = api(async () => { throw new ApiError("Bad gateway", 502) })
    expect((await run(a)).held).toBe(true)
  })

  it("says someone else decided on a 409, without claiming success", async () => {
    const a = api(async () => { throw new ApiError("already resolved", 409) })
    const r = await run(a)
    expect(r.text).toBe("Someone already decided this. Your decision was not applied.")
    expect(r.held).toBe(false)
  })

  it("keeps Core's refusal visible and doesn't hold it", async () => {
    const a = api(async () => { throw new ApiError("You can't approve writes in this workspace", 403) })
    const r = await run(a)
    expect(r).toMatchObject({ tone: "error", text: "You can't approve writes in this workspace", held: false })
  })

  it("a signed-out answer is not an unknown outcome", async () => {
    const a = api(async () => { throw new SignedOutError("Your desktop session ended. Sign in again.", 401) })
    expect((await run(a)).held).toBe(false)
  })

  it("reports a workspace change as nothing sent", async () => {
    const a = api(async () => { throw new DesktopSessionChangedError() })
    const r = await run(a)
    expect(r.text).toMatch(/Nothing was sent/)
    expect(isUnconfirmed(scope, approval.id)).toBe(false)
  })

  it("won't send a reject after the workspace changed", async () => {
    const a = api()
    const r = await run(a, { decision: "reject", stillCurrent: () => false })
    expect(a.reject).not.toHaveBeenCalled()
    expect(r.text).toMatch(/Nothing was sent/)
  })

  it("only says approved from Core's answer", async () => {
    expect((await run(api(async () => ({ status: "pending_approval" })))).text).toBe("Recorded for Send renewal email. Another approver is still needed.")
    expect((await run(api(async () => ({ success: false, message: "Policy blocked it" })))).text).toBe("Policy blocked it")
    expect((await run(api())).text).toBe("Approved: Send renewal email")
  })
})

describe("Face ID / screen lock before an approve", () => {
  const refuse = vi.fn(async () => ({ ok: false as const, text: "Not approved. Face ID was cancelled, so nothing was sent." }))

  it("sends nothing when the unlock is refused, and says so", async () => {
    const a = api()
    const r = await run(a, { confirmApprove: refuse })
    expect(a.approve).not.toHaveBeenCalled()
    expect(r).toEqual({ tone: "error", text: "Not approved. Face ID was cancelled, so nothing was sent.", held: false, stay: true })
  })

  it("passes Gravitre's risk and the title, and only asks once the request could be sent", async () => {
    const gate = vi.fn(async () => ({ ok: true as const }))
    const risky = { ...approval, context: { riskLevel: "high" } } as unknown as Approval
    await run(api(), { approval: risky, confirmApprove: gate })
    expect(gate).toHaveBeenCalledWith("high", "Send renewal email")
    gate.mockClear()
    await run(api(), { online: false, confirmApprove: gate })
    expect(gate).not.toHaveBeenCalled()
  })

  it("never asks before a reject", async () => {
    const a = api()
    const gate = vi.fn(refuse)
    await run(a, { decision: "reject", confirmApprove: gate })
    expect(gate).not.toHaveBeenCalled()
    expect(a.reject).toHaveBeenCalled()
  })
})
