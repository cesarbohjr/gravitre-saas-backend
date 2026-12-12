import { expect, test, type Page } from "@playwright/test"
import { installOverrides, ORG, persona, type Overrides } from "./fixtures"

/**
 * M1 honest run status on Run detail, ISOLATED LOCAL FIXTURES (synthetic, not Integration's exact-run
 * fixture). One run read back by a signed-in owner across pending, refused, committed and verified-outcome
 * states. Approval plus a receipt is never a verified outcome: only Core's durable evidence for this run,
 * workspace and environment shows "Independently measured · Verified", and a projection that merely claims
 * "verified" is shown as the run's own report, "Not independently checked".
 */
const RUN = "run_support_4821"
const ENV_ID = "6f0c2b8e-7d1a-4c55-9a43-0d2f6b1e9c70"
const OUTCOME_ID = "2b7d9c1e-4f60-4a8b-9e21-5c3d7a0f1b84"
const RECEIPT_ID = "9e4a1f6c-2d3b-4c7e-8a90-1b5f7d2c6e38"
const T = (m: number) => new Date(Date.now() - m * 60_000).toISOString()
const base = {
  id: RUN, workflow_id: "wf_support_routing", workflow_name: "Support escalation routing",
  environment: "production", environmentId: ENV_ID, triggered_by: "Schedule · hourly", started_at: T(44),
}
const approve = (status: string, extra = {}) => ({ id: "stp_3", name: "Approve P1 reassignment", stepType: "approval", status, orderIndex: 0, ...extra })
const write = (status: string, extra = {}) => ({ id: "stp_4", name: "Assign tickets in Zendesk", stepType: "connector", status, orderIndex: 1, ...extra })
const committedRun = {
  run: { ...base, status: "completed", completed_at: T(40) },
  steps: [approve("completed", { outputSnapshot: { decision: "approved" } }), write("completed", { outputSnapshot: { receipt_id: RECEIPT_ID } })],
}
// What Core's projection may say after approval and a receipt: it reports "verified" with no durable record.
const projectionClaimingVerified = {
  id: RUN, runId: RUN, orgId: ORG, title: "P1 tickets reassigned", status: "verified", lifecycleState: "verified",
  sections: { summary: "3 P1 tickets were reassigned in Zendesk.", verification: { verified: true, confidence: "verified", method: "Provider receipt" } },
}
const VERIFIED_CLAIM = /Independently verified|Measured target met|\bVerified\b/

async function open(page: Page, run: unknown, outcome: unknown = {}) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  const overrides: Overrides = {
    ...persona.smbOwner,
    [`GET /api/runs/${RUN}`]: { status: 200, body: run },
    [`GET /api/business-outcomes/${RUN}`]: { status: 200, body: outcome },
  }
  await installOverrides(page, overrides)
  await page.goto("/e2e/shots/run-detail")
  const outcomeCheck = page.getByRole("region", { name: "Outcome check · verification" })
  // The page answers two questions separately: did the steps run, and was the business result checked.
  await expect(outcomeCheck).toContainText("Finishing the steps and proving the business result are checked separately.")
  await expect(page.getByRole("region", { name: "What happened · execution" })).toBeVisible()
  return { errors, main: page.locator("body"), outcomeCheck }
}

const durable = (environmentId = ENV_ID, orgId = ORG) => ({
  orgId, environmentId, runId: RUN,
  effects: [{ outcomeId: OUTCOME_ID, receiptId: RECEIPT_ID, result: "success", verifiedAt: T(30).replace(/\.\d+Z$/, "Z") }],
})

test.describe("Run detail: honest status from pending to verified (synthetic fixtures)", () => {
  test("pending: waiting on approval, nothing written, nothing verified", async ({ page }) => {
    const { errors, main, outcomeCheck } = await open(page, { run: { ...base, status: "awaiting_approval" }, steps: [approve("awaiting_approval"), write("pending")] })
    await expect(page.getByRole("status").filter({ hasText: "Waiting for approval · 0 of 2 steps done" })).toBeVisible()
    await expect(page.getByText("Nothing after that step has run yet.")).toBeVisible()
    await expect(outcomeCheck).toContainText("No outcome reported")
    await expect(main).not.toContainText(VERIFIED_CLAIM)
    expect(errors).toEqual([])
  })

  test("refused: the run reads as rejected, never as done or verified", async ({ page }) => {
    const { errors, main, outcomeCheck } = await open(page, { run: { ...base, status: "rejected", completed_at: T(40) }, steps: [approve("pending"), write("skipped")] })
    await expect(page.getByRole("status").filter({ hasText: "Rejected · 0 of 2 steps done" })).toBeVisible()
    await expect(page.getByText("The approval was rejected, so the run stopped.")).toBeVisible()
    await expect(outcomeCheck).toContainText("there is no business result to check")
    await expect(main).not.toContainText(/steps finished|Completed/)
    await expect(main).not.toContainText(VERIFIED_CLAIM)
    expect(errors).toEqual([])
  })

  test("committed: approval and a receipt finish execution but are not a verified outcome", async ({ page }) => {
    const { errors, main, outcomeCheck } = await open(page, committedRun)
    await expect(page.getByText("All 2 steps finished. No business result was reported to check.")).toBeVisible()
    await expect(outcomeCheck).toContainText("No outcome reported")
    await expect(main).not.toContainText(VERIFIED_CLAIM)
    expect(errors).toEqual([])
  })

  test("committed: a projection that claims verified is shown without the claim", async ({ page }) => {
    const { errors, main, outcomeCheck } = await open(page, committedRun, { businessOutcome: projectionClaimingVerified })
    await expect(outcomeCheck).toContainText("Reported by the run")
    await expect(outcomeCheck).toContainText("Not independently checked")
    await expect(outcomeCheck).toContainText("3 P1 tickets were reassigned in Zendesk.")
    await expect(outcomeCheck).toContainText("It is not independent proof of the result.")
    await expect(outcomeCheck).not.toContainText("Independently measured")
    await expect(page.getByText("It reported a result, but nothing has independently checked it yet.")).toBeVisible()
    await expect(main).not.toContainText(VERIFIED_CLAIM)
    expect(errors).toEqual([])
  })

  test("verified outcome: only Core's durable evidence for this run and environment shows as verified", async ({ page }) => {
    const { errors, outcomeCheck } = await open(page, committedRun, { businessOutcome: projectionClaimingVerified, durableEvidence: durable() })
    await expect(outcomeCheck).toContainText("Independently measured")
    await expect(outcomeCheck).toContainText("Measured target met")
    await expect(outcomeCheck).toContainText("These are measured effects in your systems, not a verdict on the whole workflow.")
    // The run's own summary stays labelled as such next to the measured effect.
    await expect(outcomeCheck).toContainText("Not independently checked")
    expect(errors).toEqual([])
  })

  for (const [label, evidence] of [
    ["another environment", durable("11111111-2222-4333-8444-555555555555")],
    ["another workspace", durable(ENV_ID, "00000000-0000-0000-0000-000000000099")],
  ] as const) {
    test(`durable evidence for ${label} is not shown as verified`, async ({ page }) => {
      const { errors, main, outcomeCheck } = await open(page, committedRun, { businessOutcome: projectionClaimingVerified, durableEvidence: evidence })
      await expect(outcomeCheck).toContainText("Not independently checked")
      await expect(outcomeCheck).not.toContainText("Independently measured")
      await expect(main).not.toContainText(VERIFIED_CLAIM)
      expect(errors).toEqual([])
    })
  }
})
