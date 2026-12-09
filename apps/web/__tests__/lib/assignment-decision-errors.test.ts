import { beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({ apiFetch: vi.fn() }))
vi.mock("@/lib/fetcher", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/fetcher")>()),
  apiFetch: mocks.apiFetch,
}))

import { approveAssignment, rejectAssignment } from "@/lib/demo-assignments"
import { classifyWriteFailure } from "@/lib/write-outcome"

/**
 * An assignment decision must say whether Core answered. A refusal (4xx) is a refusal; a 5xx, a
 * timeout or a lost connection is "no answer", so the decision may have gone through.
 */
const reply = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })
const scope = { orgId: "org-a", environment: "production", isCurrent: () => true }

beforeEach(() => { mocks.apiFetch.mockReset() })

describe("assignment decisions keep Core's answer", () => {
  it("a 403 from Core is a refusal with Core's reason", async () => {
    mocks.apiFetch.mockResolvedValue(reply(403, { detail: "You can't approve this assignment" }))
    const err = await approveAssignment("job-1").catch((e: unknown) => e)
    expect(classifyWriteFailure(err)).toMatchObject({ kind: "refused", status: 403 })
    expect((err as Error).message).toBe("You can't approve this assignment")
  })

  it("a 504 is no answer: the decision may have gone through", async () => {
    mocks.apiFetch.mockResolvedValue(reply(504, { detail: "Upstream timed out" }))
    const err = await rejectAssignment("job-1", "Wrong account").catch((e: unknown) => e)
    expect(classifyWriteFailure(err).kind).toBe("uncertain")
  })

  it("a 409 means Core already has a decision", async () => {
    mocks.apiFetch.mockResolvedValue(reply(409, { detail: "Already approved" }))
    const err = await approveAssignment("job-1").catch((e: unknown) => e)
    expect(classifyWriteFailure(err).kind).toBe("existing")
  })

  it("is sent pinned to the workspace it was made in", async () => {
    mocks.apiFetch.mockImplementation(async () => reply(200, { jobId: "job-1", status: "running" }))
    await approveAssignment("job-1", undefined, scope)
    await rejectAssignment("job-1", "Wrong account", scope)
    for (const call of mocks.apiFetch.mock.calls) expect(call[1].workspaceScope).toBe(scope)
  })
})
