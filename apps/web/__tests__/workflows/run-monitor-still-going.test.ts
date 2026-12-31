import { expect, it, vi } from "vitest"

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  runsApi: { getWithSteps: vi.fn(async () => ({ run: { status: "running" }, steps: [] })) },
}))

import { pollWorkflowRun } from "@/lib/workflows/run-monitor"

it("gives the last status of a run that is still going when watching stops, not a failure", async () => {
  const last = await pollWorkflowRun("run-1", () => {}, { intervalMs: 1, timeoutMs: 5 })
  expect(last.status).toBe("running")
})
