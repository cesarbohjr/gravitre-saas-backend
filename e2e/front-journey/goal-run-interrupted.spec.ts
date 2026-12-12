import { expect, test, type Page } from "@playwright/test"
import { goalProgress, installOverrides, persona } from "./fixtures"

/**
 * M1 outcome display boundary (directive 7656341688) on ISOLATED LOCAL FIXTURES, not Core's joined proof.
 * Input shape: Integration's combined run 7656315180. A distinct reviewer approved, step 0 (the approved
 * ticket read) completed, step 1 failed, steps 2-3 were never reached, and there are 0 receipts and 0 provider
 * writes. Core reports such a run as `failed`, or as `partial_success` when earlier steps succeeded
 * (workflow_runs_status_check). Either way the Goal page must show it as approved and stopped:
 * never Running, completed, verified or credited.
 */
const HARNESS_NOISE =
  /net::ERR_BLOCKED_BY_CLIENT|Download the React DevTools|\[Fast Refresh\]|webpack-hmr|Failed to load resource|Encountered a script tag while rendering React component/
const PROGRESS = "/api/goals/objectives/goal_overdue/progress"

const approvedRun = (runId: string, status: string) => ({
  runId,
  playRunId: `p_${runId}`,
  status,
  approvalStatus: "approved",
  approvals: [{ approvalId: `appr_${runId}`, status: "approved" }],
  approvalsTruncated: false,
  verifiedOutcomes: [],
})

async function open(page: Page, status: string) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => m.type() === "error" && !HARNESS_NOISE.test(m.text()) && errors.push(m.text()))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  const base = goalProgress({ attributed: {}, status: "available" })
  const body = {
    ...base,
    current: null,
    currentStatus: "unknown",
    remaining: null,
    actionsAwaitingVerification: 0,
    linkedRecords: { status: "available", truncated: false, runs: [approvedRun("run_m1", status)] },
  }
  await installOverrides(page, { ...persona.smbOwner, [PROGRESS]: { body } })
  await page.goto("/e2e/shots/goal-detail")
  await expect(page.getByRole("heading", { level: 1, name: /Resolve 95% of priority tickets/ })).toBeVisible()
  return errors
}

const entry = (page: Page) => page.locator("#ledger li.gl-entry").first()

for (const [status, title] of [
  ["failed", "Run failed"],
  ["partial_success", "Run stopped partway"],
] as const) {
  test(`approved run that stopped before any effect (${status}) reads approved and stopped, never completed or credited`, async ({ page }) => {
    const errors = await open(page, status)
    const row = entry(page)
    await expect(row).toHaveCount(1)
    await expect(row.getByRole("link", { name: title })).toBeVisible()
    const steps = row.getByRole("list", { name: "What happened with this run" }).getByRole("listitem")
    await expect(steps.nth(1)).toHaveText(/Decision\s+Approved/)
    await expect(steps.nth(2)).not.toHaveText(/Confirmed by the source system/)
    await expect(steps.nth(3)).toHaveText(/Goal measurement\s+Not counted/)
    // Nothing on the row or ledger claims progress, completion or credit, and it isn't "Running".
    await expect(row).not.toContainText(/Running|in progress|Verified|completed|credited|counted toward/i)
    await expect(page.locator("#ledger")).not.toContainText(/Verified success|SLA met|moved the goal/i)
    // Shown with the problems, and the next step points at the run, not at waiting.
    await expect(row).toHaveAttribute("data-kind", status === "failed" ? "failed" : "interrupted")
    await expect(page.locator(".gl-next-detail").first()).toContainText("doesn't retry")
    expect(errors).toEqual([])
  })
}
