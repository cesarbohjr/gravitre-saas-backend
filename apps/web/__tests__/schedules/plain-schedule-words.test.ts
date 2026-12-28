import { describe, expect, it } from "vitest"
import { fromRun, plainItem, type ScheduledItem } from "@/lib/schedules"
import type { Run } from "@/types/api"

const USER_ID = "7b0a3c1e-6f0d-4a52-9d1f-2c5f0f4a9e11"
const run = (over: Record<string, unknown>) =>
  fromRun({ id: "r1", status: "pending_approval", run_type: "manual", duration_ms: 192_000, ...over } as unknown as Run)

describe("schedule wording", () => {
  it("shows the name of who triggered a run, never the user id", () => {
    expect(run({ triggered_by: USER_ID, triggeredByName: "Dana West" }).meta?.["Triggered by"]).toBe("Dana West")
    expect(run({ triggered_by: USER_ID, triggered_by_name: "Dana West" }).meta?.["Triggered by"]).toBe("Dana West")
    expect(run({ triggered_by: USER_ID }).meta?.["Triggered by"]).toBe("A teammate")
    expect(run({ triggered_by: USER_ID, triggerType: "schedule" }).meta?.["Triggered by"]).toBe("Schedule")
    expect(run({ triggered_by: USER_ID, trigger_type: "schedule" }).meta?.["Triggered by"]).toBe("Schedule")
    expect(run({}).meta?.["Triggered by"]).toBeUndefined()
    expect(JSON.stringify(run({ triggered_by: USER_ID }).meta)).not.toContain(USER_ID)
  })

  it("puts status, type and duration in plain words", () => {
    const item = run({})
    expect(item.subtitle).toBe("Waiting for approval · Started by a person")
    expect(item.meta?.Status).toBe("Waiting for approval")
    expect(item.meta?.Duration).toBe("3m 12s")
  })

  it("cleans the stored values the schedules API sends", () => {
    const base = { id: "x", status: "upcoming" } as unknown as ScheduledItem
    expect(plainItem({ ...base, kind: "workflow", title: "Digest", cron: "0 9 * * 1-5", subtitle: "0 9 * * 1-5" }).subtitle).not.toContain("*")
    expect(plainItem({ ...base, kind: "job", title: "Training job (gpt-4o-mini)", subtitle: "queued" }).title).toBe("Training job")
    const task = plainItem({ ...base, kind: "task", title: "Run · MSP Prospecting", subtitle: "pending_approval · manual" })
    expect([task.title, task.subtitle]).toEqual(["MSP Prospecting", "Waiting for approval · Started by a person"])
  })
})
