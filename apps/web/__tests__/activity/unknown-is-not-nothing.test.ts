import { describe, expect, it } from "vitest"
import { outcomeLine, plainFields, verdictOf } from "@/app/(app)/activity/activity-words"

const outcome = (status: string, steps: string[], verification: object = {}) =>
  ({ status, sections: { timeline: steps.map((s, i) => ({ label: `Step ${i + 1}`, status: s })), verification } }) as never

describe("Activity never says nothing happened when it can't tell", () => {
  it("an unreadable step state", () => {
    const o = outcome("failed", ["unknown", "unknown"])
    expect(outcomeLine(o)).toMatch(/can’t tell how far it got/)
    expect(verdictOf(o).label).not.toBe("Nothing to check")
  })
  it("steps that are known not to have run", () => {
    const o = outcome("cancelled", ["pending", "pending"])
    expect(outcomeLine(o)).toBe("It stopped before any step ran.")
    expect(verdictOf(o).label).toBe("Nothing to check")
  })
  it("a run still going hasn't stopped", () => expect(outcomeLine(outcome("running", ["pending"]))).not.toMatch(/stopped/))
  it("an unconfirmed change asks for a check, not a retry", () => {
    const finding = "0 of 1 changes were confirmed in the connected app."
    expect(verdictOf(outcome("verification_inconclusive", ["completed"], { verified: false, finding }))).toEqual({ tone: "amber", label: "Couldn’t confirm", detail: finding })
  })
  it("nested values are listed and secrets are not", () => {
    expect(plainFields({ properties: { stage: "Won", api_key: "x" }, tags: ["a", "b"], rows: [{}, {}] })).toEqual([["Properties: stage", "Won"], ["Tags", "a, b"], ["Rows", "2 items"]])
  })
  it("numbers, dates and addresses in a list read exactly as sent", () => {
    expect(plainFields({ amounts: [12.5, -5], dates: ["2026-12-28"], to: ["maya@example.com"], before: { stage: "Open" }, after: { stage: "Won" } })).toEqual([
      ["Amounts", "12.5, -5"], ["Dates", "2026-12-28"], ["To", "maya@example.com"], ["Before: stage", "Open"], ["After: stage", "Won"],
    ])
  })
})
