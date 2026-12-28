import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, noHorizontalOverflow, persona, type Overrides } from "./fixtures"

/**
 * The unconfirmed-decision rule on an agent assignment, ISOLATED LOCAL FIXTURES (no Core): when
 * Approve gets no answer from Core, the review dialog says it may or may not have gone through,
 * moves focus there and offers no second Approve or Reject; the page keeps saying so after the
 * dialog closes. Nothing is retried. A refusal Core answered stays a refusal.
 */
const JOB = "job_shot_blocked"
const APPROVE = `POST /api/assignments/${JOB}/approve`
const HARNESS_NOISE =
  /net::ERR_BLOCKED_BY_CLIENT|Download the React DevTools|\[Fast Refresh\]|webpack-hmr|Failed to load resource|Encountered a script tag while rendering React component/

const waitingJob = {
  jobId: JOB,
  kind: "agent_task",
  status: "completed",
  sessionId: null,
  attempts: 1,
  error: null,
  createdAt: "2026-12-08T07:00:00Z",
  finishedAt: "2026-12-08T07:05:00Z",
  result: {
    agent_name: "Deal desk agent",
    action_title: "Send renewal reminders for Q4 contracts",
    task: { description: "Draft renewal reminders for contracts expiring in Q4." },
    summary: "12 renewal emails drafted for review.",
    requires_approval: true,
    human_input_prompt: "Send 12 renewal emails from the account owner's mailbox?",
    tool_call_count: 2,
  },
}

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => m.type() === "error" && !HARNESS_NOISE.test(m.text()) && errors.push(m.text()))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  await installOverrides(page, { ...persona.smbOwner, [`/api/agent-jobs/${JOB}`]: { body: waitingJob }, ...overrides })
  await page.goto("/e2e/shots/assignment-detail")
  await page.getByRole("button", { name: "Review", exact: true }).click()
  return errors
}

const dialog = (page: Page) => page.getByRole("dialog")
const notice = (page: Page) => page.getByRole("status").filter({ hasText: "didn't get an answer" })

test.describe("Assignment: an unconfirmed decision", () => {
  test("no answer from Core: said in the dialog with focus, nothing offered again, page keeps saying so", async ({ page }, info) => {
    const errors = await open(page, { [APPROVE]: { status: 504, body: { detail: "Upstream timed out" } } })
    await dialog(page).getByRole("button", { name: "Approve" }).click()
    await expect.poll(() => calls(page, APPROVE)).toBe(1)
    await expect(notice(page)).toBeVisible()
    await expect(notice(page)).toContainText("may or may not have gone through")
    await expect(notice(page)).toBeFocused()
    await expect(dialog(page).getByRole("button", { name: "Approve" })).toBeDisabled()
    await expect(dialog(page).getByRole("button", { name: "Reject", exact: true })).toBeDisabled()
    await expect(page.getByText("Upstream timed out")).toHaveCount(0)
    await expect(page.getByText(/^Approved$/)).toHaveCount(0)
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-assignment-approval-unconfirmed.png` })

    await page.keyboard.press("Escape")
    await expect(dialog(page)).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Review", exact: true })).toBeDisabled()
    await expect(notice(page)).toBeVisible()
    await page.waitForTimeout(400)
    expect(await calls(page, APPROVE)).toBe(1)
    const { scrollWidth, innerWidth } = await noHorizontalOverflow(page)
    expect(scrollWidth).toBeLessThanOrEqual(innerWidth + 1)
    expect(errors).toEqual([])
  })

  test("control: a refusal Core answered stays a refusal and the decision stays available", async ({ page }) => {
    const errors = await open(page, { [APPROVE]: { status: 403, body: { detail: "You can't approve this assignment" } } })
    await dialog(page).getByRole("button", { name: "Approve" }).click()
    await expect(dialog(page).getByRole("alert")).toContainText("You can't approve this assignment")
    await expect(notice(page)).toHaveCount(0)
    await expect(dialog(page).getByRole("button", { name: "Approve" })).toBeEnabled()
    expect(await calls(page, APPROVE)).toBe(1)
    expect(errors).toEqual([])
  })
})
