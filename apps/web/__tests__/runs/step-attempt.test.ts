import { describe, expect, it } from "vitest"
import { interruptedAttemptNote, isInterruptedAttempt, supersededByOf } from "@/lib/runs/step-attempt"

describe("step attempts (directive 7659316621, Core contract 7659311216)", () => {
  it("is historical only when attemptDisposition is exactly 'interrupted'", () => {
    expect(isInterruptedAttempt({ attemptDisposition: "interrupted" })).toBe(true)
    for (const value of [undefined, null, "", "Interrupted", "running", "superseded", true]) {
      expect(isInterruptedAttempt({ attemptDisposition: value })).toBe(false)
    }
    expect(isInterruptedAttempt({})).toBe(false)
    expect(isInterruptedAttempt(null)).toBe(false)
  })

  it("reads supersededBy only for an interrupted attempt", () => {
    expect(supersededByOf({ attemptDisposition: "interrupted", supersededBy: "stp_2" })).toBe("stp_2")
    expect(supersededByOf({ attemptDisposition: null, supersededBy: "stp_2" })).toBeNull()
    expect(supersededByOf({ attemptDisposition: "interrupted", supersededBy: "  " })).toBeNull()
    expect(supersededByOf({ attemptDisposition: "interrupted", supersededBy: 7 })).toBeNull()
  })

  it("never says the later attempt succeeded", () => {
    for (const note of [interruptedAttemptNote(true), interruptedAttemptNote(false)]) {
      expect(note).toMatch(/isn't running/)
      expect(note).not.toMatch(/succeed|success|worked|applied|completed/i)
    }
    expect(interruptedAttemptNote(true)).toMatch(/later attempt/)
    expect(interruptedAttemptNote(false)).not.toMatch(/later attempt/)
  })
})
