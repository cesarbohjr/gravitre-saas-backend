import { describe, expect, it } from "vitest"
import { summarizeActivityLog, summarizeStepActivity, summarizeStepError, summarizeStepPayload } from "@/lib/runs/step-summary"

describe("summarizeActivityLog", () => {
  it("turns execution-engine JSON into readable facts", () => {
    const raw = JSON.stringify({
      node_id: "hubspot_crm_sync",
      step_type: "invoke_tool",
      duration_ms: 42,
      attempts: 1,
      input: {
        upstream_outputs: {},
        config: {
          action: "clay.crm.sync",
          instruction: "Call clay.crm.sync with records=$enriched_records",
          param_sources: {
            records: "$enriched_records",
            crm: "hubspot",
            crm_connector_id: "$hubspot_connector_id",
          },
        },
      },
      output: null,
      error_code: "step_failed",
      error_message: "clay.crm.sync requires records or record",
    })
    const summary = summarizeActivityLog(raw)
    expect(summary.isStructured).toBe(true)
    expect(summary.headline).toMatch(/no contact records/i)
    expect(summary.facts.some((f) => f.label === "From earlier steps" && /none/i.test(f.value))).toBe(true)
    expect(summary.facts.some((f) => f.label === "Action")).toBe(true)
    expect(summary.facts.some((f) => f.label === "Values used")).toBe(true)
    // Stored names and ids stay out of what people read.
    expect(JSON.stringify([summary.headline, summary.facts])).not.toMatch(/clay\.crm|invoke_tool|enriched_records|\$/)
  })

  it("summarizeStepActivity handles array logs", () => {
    const rows = summarizeStepActivity([
      JSON.stringify({
        step_type: "invoke_tool",
        input: { upstream_outputs: { clay_push: { records: [1] } }, config: { action: "clay.crm.sync" } },
        output: { synced: [] },
      }),
    ])
    expect(rows).toHaveLength(1)
    expect(rows[0].isStructured).toBe(true)
    expect(rows[0].facts.some((f) => f.label === "From earlier steps" && f.value.includes("1"))).toBe(true)
  })

  it("translates clay.crm.sync missing records errors", () => {
    const err = summarizeStepError("clay.crm.sync requires records or record")
    expect(err?.title).toMatch(/no contact records/i)
    expect(err?.fix).toBeTruthy()
  })
})

describe("codes and ids in what a step recorded", () => {
  it("reads stored keys as words and never shows an id", () => {
    const run = "f1ebbc9d-73c7-4c09-869e-8df919288005"
    expect(summarizeStepError("record_refused")?.title).toBe("Record refused")
    expect(summarizeStepError(`Run ${run} failed.`)?.title).toBe("Run failed.")
    expect(summarizeStepError('{"code":"x"}')?.title).toBe("This step didn’t finish.")
    const read = JSON.stringify(summarizeStepPayload({ ticket_status: "closed_won", workflow_id: run }))
    expect(read).toContain("Ticket status: Closed won")
    expect(read).not.toContain(run)
  })
})

describe("a step whose app couldn't be used", () => {
  it("keeps Core's advice instead of the general authentication one", () => {
    const line = "Gravitre couldn't use its connection to this app, so this step didn't finish. Reconnect the app before you run it again."
    expect(summarizeStepError(line)).toEqual({
      title: "Gravitre couldn't use its connection to this app, so this step didn't finish.",
      fix: "Reconnect the app before you run it again.",
    })
    expect(summarizeStepError("Step execution failed (401)")?.fix).toMatch(/Reconnect the connector/)
  })
})
