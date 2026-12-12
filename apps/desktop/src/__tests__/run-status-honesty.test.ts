import { describe, expect, it } from "vitest"
import { activityStatus } from "../lib/model"

/**
 * M1 honest run status on the Desktop path: an approval or a receipt-bearing write reads as what it is.
 * Only Core's own "verified" status may read as verified; the Desktop never upgrades a status to it.
 */
const label = (status: string) => activityStatus({ status } as Parameters<typeof activityStatus>[0]).label

describe("Desktop activity status honesty", () => {
  it("an approval reads Approved, not Done or Verified", () => {
    expect(label("approved")).toBe("Approved")
  })

  it("pending and refused decisions read as waiting and rejected", () => {
    expect(label("pending_approval")).toBe("Waiting")
    expect(label("rejected")).toBe("Rejected")
  })

  it("a finished write reads Done, never Verified", () => {
    for (const status of ["completed", "succeeded", "sent", "updated", "actioned"]) {
      expect(label(status)).not.toMatch(/verified/i)
    }
  })

  it("only Core's own verified status reads as verified", () => {
    expect(label("verified")).toBe("Verified")
  })
})
