import { describe, expect, it } from "vitest"
import { rollbackRunReceipt } from "@/lib/runs/run-outcome-display"

const original = "a2508bde-640c-4ed2-9a13-c0bbb1230001"
const rollback = "b2508bde-640c-4ed2-9a13-c0bbb1230002"

describe("rollback run receipt", () => {
  it("tracks the new run while keeping the receipt scoped to the original page", () => {
    expect(rollbackRunReceipt(original, { run_id: rollback })).toEqual({
      originalRunId: original,
      href: `/runs/${rollback}`,
    })
  })

  it.each([undefined, original, original.toUpperCase(), "../activity", "https://example.com", 42])(
    "keeps an acknowledged submission but does not link an invalid or same-run ID %s",
    (runId) => {
      expect(rollbackRunReceipt(original, { run_id: runId })).toEqual({
        originalRunId: original,
        href: null,
      })
    },
  )
})
