import { beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({ apiFetch: vi.fn() }))
vi.mock("@/lib/fetcher", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/fetcher")>()),
  apiFetch: mocks.apiFetch,
}))

import { fetchAssignmentJob, pushAssignmentDeliverable, updateAssignmentDeliverable } from "@/lib/demo-assignments"
import { classifyWriteFailure } from "@/lib/write-outcome"

/** Reads and the other assignment writes keep Core's answer and the workspace they were made in. */
const reply = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })
const scope = { orgId: "org-a", environment: "production", isCurrent: () => true }

beforeEach(() => { mocks.apiFetch.mockReset() })

describe("assignment read", () => {
  it("is sent pinned to the workspace", async () => {
    mocks.apiFetch.mockImplementation(async () => reply(200, { jobId: "job-1", status: "completed" }))
    await fetchAssignmentJob("job-1", scope)
    expect(mocks.apiFetch.mock.calls[0][1].workspaceScope).toBe(scope)
  })

  it("keeps Core's 403 instead of calling it not found", async () => {
    mocks.apiFetch.mockImplementation(async () => reply(403, { detail: "Not a member of this workspace" }))
    const err = await fetchAssignmentJob("job-1", scope).catch((e: unknown) => e)
    expect(classifyWriteFailure(err)).toMatchObject({ kind: "refused", status: 403 })
    expect((err as Error).message).toBe("Not a member of this workspace")
  })

  it("a lost connection stays a lost connection, not \"not found\"", async () => {
    mocks.apiFetch.mockImplementation(async () => { throw new TypeError("Failed to fetch") })
    const err = await fetchAssignmentJob("job-1", scope).catch((e: unknown) => e)
    expect((err as Error).message).not.toBe("Assignment not found")
    expect(classifyWriteFailure(err).kind).toBe("uncertain")
  })
})

describe("push and edit", () => {
  it("are sent pinned to the workspace", async () => {
    mocks.apiFetch.mockImplementation(async () => reply(200, { ok: true }))
    await pushAssignmentDeliverable("job-1", scope)
    await updateAssignmentDeliverable("job-1", "text", scope)
    for (const call of mocks.apiFetch.mock.calls) expect(call[1].workspaceScope).toBe(scope)
  })

  it("keep Core's status, so a refusal isn't taken for no answer", async () => {
    mocks.apiFetch.mockImplementation(async () => reply(403, { detail: "Pushing needs an admin" }))
    expect(classifyWriteFailure(await pushAssignmentDeliverable("job-1").catch((e: unknown) => e)).kind).toBe("refused")
    expect(classifyWriteFailure(await updateAssignmentDeliverable("job-1", "x").catch((e: unknown) => e)).kind).toBe("refused")
    mocks.apiFetch.mockImplementation(async () => reply(502, { detail: "Bad gateway" }))
    expect(classifyWriteFailure(await pushAssignmentDeliverable("job-1").catch((e: unknown) => e)).kind).toBe("uncertain")
  })
})
