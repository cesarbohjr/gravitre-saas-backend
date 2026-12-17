import { describe, expect, it } from "vitest"
import { readInRunTargetConfirmation } from "@/lib/in-run-target-confirmation"

const proposal = {
  status: "proposal", gateId: "review", objectiveId: "goal", revisionId: "rev", environmentId: "env",
  evidenceFingerprint: "a".repeat(64), currency: "CAD",
  target: { value: "100.50", start: "2027-01-01", endExclusive: "2027-02-01" },
}
const context = (packet: unknown) => ({ node_id: "review", objective_target_confirmation: packet })

describe("in-run target confirmation", () => {
  it("shows the exact target and selector separately from write approval", () => {
    const result = readInRunTargetConfirmation(context(proposal))
    expect(result).toMatchObject({ state: "ready", amount: "100.50", currency: "CAD",
      start: "2027-01-01", endExclusive: "2027-02-01",
      selection: { gateId: "review", evidenceFingerprint: "a".repeat(64) } })
    expect(readInRunTargetConfirmation(context({ ...proposal, revisionId: "new" }))).not.toEqual(result)
  })
  it("keeps explicit-target and legacy gates unchanged", () => {
    expect(readInRunTargetConfirmation({ proposed_writes: [] })).toEqual({ state: "none" })
  })
  it.each([null, { status: "unavailable" }, { ...proposal, gateId: "other" },
    { ...proposal, evidenceFingerprint: "bad" }, { ...proposal, target: { ...proposal.target, value: "0" } },
    { ...proposal, currency: "???" }])("refuses invalid or unavailable proposals", (packet) => {
    expect(readInRunTargetConfirmation(context(packet))).toEqual({ state: "unavailable" })
  })
})
