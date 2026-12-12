import { describe, expect, it } from "vitest"
import { memoryDecisionHeldMessage } from "@/components/intelligence/org-memory-section"

describe("memoryDecisionHeldMessage", () => {
  it("names the decision and never invites an immediate retry", () => {
    for (const [action, past] of [
      ["approve", "approved for your organization"],
      ["reject", "rejected"],
      ["rollback", "rolled back"],
    ] as const) {
      const message = memoryDecisionHeldMessage(action)
      expect(message).toContain(`couldn’t confirm whether this memory was ${past}.`)
      expect(message).toContain("Reload the page")
      expect(message).not.toMatch(/try again/i)
    }
  })
})
