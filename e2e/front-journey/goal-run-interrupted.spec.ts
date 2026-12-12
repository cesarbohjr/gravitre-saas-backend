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

/** Directive 7656536360 items 1-3: Core's other non-running statuses, each with no receipt. */
for (const c of [
  {
    status: "verification_inconclusive",
    kind: "inconclusive",
    title: "Checked, no proof of a change",
    confirmation: /Provider confirmation\s+Checked, couldn't be confirmed/,
    next: /A check couldn't confirm a change/,
    nextDetail: "doesn't retry",
  },
  { status: "paused", kind: "paused", title: "Run paused", confirmation: /Provider confirmation\s+Paused before any confirmed change/, next: null, nextDetail: null },
  {
    status: "flagged_for_review",
    kind: "flagged",
    title: "Run flagged for review",
    confirmation: /Provider confirmation\s+Held for review/,
    next: /A run is flagged for review/,
    nextDetail: "someone with access reviews it",
  },
] as const) {
  test(`${c.status}: its own state, never Running, failed, completed or credited`, async ({ page }) => {
    const errors = await open(page, c.status)
    const row = entry(page)
    await expect(row).toHaveAttribute("data-kind", c.kind)
    await expect(row.getByRole("link", { name: c.title })).toBeVisible()
    const steps = row.getByRole("list", { name: "What happened with this run" }).getByRole("listitem")
    await expect(steps.nth(1)).toHaveText(/Decision\s+Approved/)
    await expect(steps.nth(2)).toHaveText(c.confirmation)
    await expect(steps.nth(3)).toHaveText(/Goal measurement\s+Not counted/)
    // Case-sensitive "Running" is the badge; the honest copy may say "isn't running".
    await expect(row).not.toContainText(/\bRunning\b|[Ii]n progress|[Vv]erified|[Cc]ompleted|[Cc]redited|counted toward|[Ff]ailed/)
    // The flagged run is not a decision waiting on this person, and nothing offers to resume or approve.
    await expect(row.getByRole("link", { name: /Review decision|Approve|Resume/ })).toHaveCount(0)
    await expect(page.getByRole("button", { name: /Resume/ })).toHaveCount(0)
    if (c.next) {
      await expect(page.locator(".gl-next").first()).toContainText(c.next)
      await expect(page.locator(".gl-next-detail").first()).toContainText(c.nextDetail!)
    } else {
      await expect(page.locator(".gl-next-detail").first()).not.toContainText(/doesn't retry|reviews it/)
    }
    expect(errors).toEqual([])
  })
}
