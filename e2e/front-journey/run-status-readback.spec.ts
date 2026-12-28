import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, ORG, persona, setReplies, type Overrides } from "./fixtures"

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
const planOf = (...names: string[]) => ({ graph: { nodes: names.map((name) => ({ name, node_type: "connector" })) } })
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
    await expect(outcomeCheck).toContainText("No result reported")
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

  // Running the whole thing again would repeat the change that was already made.
  test("partly done: only the failed step can be retried, the whole run isn't offered again, and focus lands on the result", async ({ page }) => {
    const partly = { run: { ...base, status: "partial_success", completed_at: T(40), definitionSnapshot: planOf("Assign tickets in Zendesk", "Tell the customer") }, steps: [write("completed"), { ...write("failed"), id: "stp_5", name: "Tell the customer", orderIndex: 2 }] }
    const retry = `POST /api/runs/${RUN}/steps/stp_5/retry`
    const { errors } = await open(page, partly)
    await expect(page.getByRole("button", { name: "Run again" })).toHaveCount(0)
    const button = page.getByRole("button", { name: "Retry the failed step" })
    await expect(button).toHaveAccessibleDescription("Retrying repeats only “Tell the customer”. The finished steps aren't done again.")
    await setReplies(page, { [retry]: { body: { success: true, status: "completed" } }, [`GET /api/runs/${RUN}`]: { body: committedRun } })
    await button.focus()
    await page.keyboard.press("Enter")
    await expect(button).toHaveCount(0)
    expect(await calls(page, retry)).toBe(1)
    await expect(page.getByRole("heading", { level: 1 })).toBeFocused()
    expect(errors).toEqual([])
  })

  for (const [label, first, second] of [["a later step already finished", "failed", "completed"], ["a later step never started and has no record", "completed", "failed"]] as const)
  test(`partly done, ${label}: no retry that would run other steps too`, async ({ page }) => {
    const plan = planOf("Assign tickets in Zendesk", "Tell the customer", ...(second === "failed" ? ["Close the case"] : []))
    const partly = { run: { ...base, status: "partial_success", completed_at: T(40), definitionSnapshot: plan }, steps: [write(first), { ...write(second), id: "stp_5", name: "Tell the customer", orderIndex: 2 }] }
    const { errors } = await open(page, partly)
    await expect(page.getByRole("button", { name: /Run again|Retry the failed step/ })).toHaveCount(0)
    await expect(page.getByText("A new run repeats every step, including the finished ones.")).toBeVisible()
    expect(errors).toEqual([])
  })

  test("partly done: headed by the run's name, and the advice agrees with Retry the failed step", async ({ page }) => {
    const partly = { run: { ...base, status: "partial_success", completed_at: T(40), definitionSnapshot: planOf("Assign tickets in Zendesk", "Tell the customer") }, steps: [write("completed"), { ...write("failed"), id: "stp_5", name: "Tell the customer", orderIndex: 2 }] }
    const { errors, outcomeCheck } = await open(page, partly, { businessOutcome: {
      ...projectionClaimingVerified, title: "The connected app wasn't available, so this step didn't finish.",
      sections: { summary: "1 of 2 changes confirmed.", verification: { verified: false, nextActions: ["Don't run this again until you have checked."] } },
    } })
    await expect(page.getByRole("heading", { level: 1, name: "Support escalation routing" })).toBeVisible()
    // The run's own report stays whole under Full result. The advice in view is the page's.
    const advice = outcomeCheck.getByRole("list", { name: "What to do next" }).locator("visible=true")
    await expect(advice).toContainText("check the finished changes")
    await expect(advice).toContainText("Retrying repeats only “Tell the customer”.")
    await expect(advice).not.toContainText("until you have checked")
    expect(errors).toEqual([])
  })

  test("failed after a finished step: says Run again repeats it", async ({ page }) => {
    const { errors } = await open(page, { run: { ...base, status: "failed", completed_at: T(40) }, steps: [write("completed"), { ...write("failed"), id: "stp_5", name: "Tell the customer", orderIndex: 2 }] })
    await expect(page.getByRole("button", { name: "Run again" })).toHaveAccessibleDescription(/repeats every step, including the finished ones/)
    expect(errors).toEqual([])
  })

  test("failed before any step finished: no result is claimed, and nothing warns about finished steps", async ({ page }) => {
    const { errors, main } = await open(page, { run: { ...base, status: "failed", completed_at: T(40) }, steps: [write("failed")] }, { businessOutcome: projectionClaimingVerified })
    await expect(main).not.toContainText("It reported a result")
    await expect(main).not.toContainText("including the finished ones")
    await expect(main).not.toContainText("The run says it finished its change")
    await expect(page.getByRole("button", { name: "Run again" })).toBeVisible()
    expect(errors).toEqual([])
  })

  test("a change cut off partway counts as unconfirmed: no Run again", async ({ page }) => {
    const { errors } = await open(page, { run: { ...base, status: "flagged_for_review", completed_at: T(40) }, steps: [write("failed", { errorCode: "interrupted", isRetryable: false })] })
    await expect(page.getByRole("button", { name: /Run again|Retry the failed step/ })).toHaveCount(0)
    expect(errors).toEqual([])
  })

  test("a change that was never confirmed offers no way to run it again from here", async ({ page }) => {
    const { errors, main } = await open(page, { run: { ...base, status: "verification_inconclusive", completed_at: T(40) }, steps: [write("completed")] })
    await expect(page.getByRole("button", { name: /Run again|Retry the failed step/ })).toHaveCount(0)
    await expect(main).not.toContainText(VERIFIED_CLAIM)
    expect(errors).toEqual([])
  })

  test("committed: approval and a receipt finish execution but are not a verified outcome", async ({ page }) => {
    const { errors, main, outcomeCheck } = await open(page, committedRun)
    await expect(page.getByText("All 2 steps finished. No business result was reported to check.")).toBeVisible()
    await expect(outcomeCheck).toContainText("No result reported")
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
