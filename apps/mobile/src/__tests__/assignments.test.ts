import { beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError, DesktopSessionChangedError, SignedOutError } from "@companion/api"
import { isUnconfirmed, jobScopeKey, reconcileJobs } from "@companion/recovery"
import { OFFLINE_DECISIONS } from "../lib/decide"
import { actOnAssignment, ASSIGNMENT_HELD, ASSIGNMENT_UNCONFIRMED, WORKSPACE_CHANGED } from "../lib/assignments"
import { allowApprove } from "./helpers/lock"

const jobScope = jobScopeKey("org-1", "production")
const waiting = { id: "job-1", title: "Update the renewal quote", status: "waiting" as const }
const running = { id: "job-2", title: "Sync accounts", status: "running" as const }

function api(fail?: unknown) {
  const call = vi.fn(async () => { if (fail) throw fail })
  return { approveJob: call, rejectJob: vi.fn(async (_id: string, _r: string) => { if (fail) throw fail }), pauseJob: vi.fn(async () => { if (fail) throw fail }) }
}
const run = (a: ReturnType<typeof api>, over: Partial<Parameters<typeof actOnAssignment>[0]> = {}) =>
  actOnAssignment({ api: a, jobScope, assignment: waiting, action: "approve", online: true, stillCurrent: () => true, confirmApprove: allowApprove, ...over })

beforeEach(() => localStorage.clear())

describe("mobile assignment decisions", () => {
  it("approves once and says so only from Core's answer", async () => {
    const a = api()
    expect(await run(a)).toEqual({ tone: "ok", text: "Approved: Update the renewal quote", held: false })
    expect(a.approveJob).toHaveBeenCalledExactlyOnceWith("job-1")
  })

  it("sends nothing offline and queues nothing", async () => {
    const a = api()
    expect((await run(a, { online: false })).text).toBe(OFFLINE_DECISIONS)
    expect(a.approveJob).not.toHaveBeenCalled()
    expect(isUnconfirmed(jobScope, "job-1")).toBe(false)
  })

  it("sends nothing when the workspace changed before the tap", async () => {
    const a = api()
    expect((await run(a, { stillCurrent: () => false })).text).toBe(WORKSPACE_CHANGED)
    expect(a.approveJob).not.toHaveBeenCalled()
  })

  it("holds a decision whose answer never came back and never sends it again", async () => {
    const a = api(new TypeError("Load failed"))
    expect(await run(a)).toMatchObject({ text: ASSIGNMENT_UNCONFIRMED, held: true })
    expect(isUnconfirmed(jobScope, "job-1")).toBe(true)
    expect(await run(a, { action: "reject" })).toMatchObject({ text: ASSIGNMENT_HELD, held: true })
    expect(a.approveJob).toHaveBeenCalledTimes(1)
    expect(a.rejectJob).not.toHaveBeenCalled()
  })

  it("holds a 5xx: Core may have applied it", async () => {
    expect((await run(api(new ApiError("Bad gateway", 502)))).held).toBe(true)
  })

  it("keeps Core's refusal as written and does not hold it", async () => {
    const r = await run(api(new ApiError("Your role can't approve this assignment", 403)))
    expect(r).toMatchObject({ tone: "error", text: "Your role can't approve this assignment", held: false })
    expect(isUnconfirmed(jobScope, "job-1")).toBe(false)
  })

  it("a signed-out answer and a workspace switch mid-request are not unknown outcomes", async () => {
    expect((await run(api(new SignedOutError("Sign in again.", 401)))).held).toBe(false)
    expect(await run(api(new DesktopSessionChangedError()))).toEqual({ tone: "error", text: WORKSPACE_CHANGED, held: false })
  })

  it("trims the reject reason and caps it at 500 characters", async () => {
    const a = api()
    await run(a, { action: "reject", reason: `  ${"x".repeat(600)}  ` })
    expect(a.rejectJob).toHaveBeenCalledExactlyOnceWith("job-1", "x".repeat(500))
  })

  it("refuses to decide an assignment that isn't waiting, and to pause one that isn't running", async () => {
    const a = api()
    expect((await run(a, { assignment: running })).text).toMatch(/isn't waiting for a decision/)
    expect((await run(a, { assignment: waiting, action: "pause" })).text).toMatch(/isn't running/)
    expect(a.approveJob).not.toHaveBeenCalled()
    expect(a.pauseJob).not.toHaveBeenCalled()
  })

  it("a pause with no answer is never called done and is not held", async () => {
    const r = await run(api(new TypeError("Load failed")), { assignment: running, action: "pause" })
    expect(r).toMatchObject({ tone: "error", held: false })
    expect(r.text).toMatch(/couldn't confirm the pause/)
    expect(isUnconfirmed(jobScope, "job-2")).toBe(false)
  })

  it("Core's list settles a held decision; until then it says it still waits", async () => {
    await run(api(new TypeError("Load failed")))
    expect(reconcileJobs(jobScope, [{ id: "job-1", title: waiting.title, status: "waiting" }])[0]).toMatch(/still shows as waiting/)
    expect(reconcileJobs(jobScope, [{ id: "job-1", title: waiting.title, status: "done" }])[0]).toMatch(/Core shows it as done/)
    expect(isUnconfirmed(jobScope, "job-1")).toBe(false)
  })
})

describe("Face ID / screen lock before approving an assignment", () => {
  const refuse = async () => ({ ok: false as const, text: "Not approved. Face ID was cancelled, so nothing was sent." })

  it("sends nothing when the unlock is refused; reject and pause never ask", async () => {
    const a = api()
    const r = await run(a, { confirmApprove: refuse })
    expect(a.approveJob).not.toHaveBeenCalled()
    expect(r.text).toBe("Not approved. Face ID was cancelled, so nothing was sent.")
    const gate = vi.fn(refuse)
    await run(a, { action: "reject", reason: "no", confirmApprove: gate })
    expect(gate).not.toHaveBeenCalled()
    expect(a.rejectJob).toHaveBeenCalled()
  })

  it("treats an assignment's risk as unknown, and sends nothing if the workspace changed during the unlock", async () => {
    const a = api()
    let current = true
    const gate = vi.fn(async () => { current = false; return { ok: true as const } })
    const r = await run(a, { confirmApprove: gate, stillCurrent: () => current })
    expect(gate).toHaveBeenCalledWith(null, expect.any(String))
    expect(a.approveJob).not.toHaveBeenCalled()
    expect(r.held).toBe(false)
  })
})
