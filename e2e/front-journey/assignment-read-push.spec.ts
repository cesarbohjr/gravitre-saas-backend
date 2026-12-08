import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, noHorizontalOverflow, persona, type Overrides } from "./fixtures"

/**
 * Reading and pushing an agent assignment, ISOLATED LOCAL FIXTURES (no Core). A push writes outside
 * Gravitre: when Core doesn't answer, the page says it may or may not have been delivered, moves
 * focus there and doesn't offer Push again. Nothing is retried. A refusal Core answered says nothing
 * was pushed. A read Core refuses is shown as no access, not as a missing or demo assignment.
 */
const JOB = "job_shot_blocked"
const READ = `/api/agent-jobs/${JOB}`
const PUSH = `POST /api/assignments/${JOB}/push`
const HARNESS_NOISE =
  /net::ERR_BLOCKED_BY_CLIENT|Download the React DevTools|\[Fast Refresh\]|webpack-hmr|Failed to load resource|Encountered a script tag while rendering React component/

const finishedJob = {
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
    action_title: "Summarise Q4 renewal risk",
    task: { description: "Summarise renewal risk for Q4 contracts." },
    answer: "Three Q4 renewals are at risk; owners have been noted.",
    destination: "HubSpot",
    requires_approval: false,
    tool_call_count: 2,
  },
}

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => m.type() === "error" && !HARNESS_NOISE.test(m.text()) && errors.push(m.text()))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  await installOverrides(page, { ...persona.smbOwner, [READ]: { body: finishedJob }, ...overrides })
  await page.goto("/e2e/shots/assignment-detail")
  return errors
}

const pushButton = (page: Page) => page.getByRole("button", { name: "Push", exact: true })
const notice = (page: Page) => page.getByRole("status").filter({ hasText: "may or may not have been delivered" })

test.describe("Assignment: read and push", () => {
  test("no answer to a push: said in place with focus, Push not offered again, nothing retried", async ({ page }, info) => {
    const errors = await open(page, { [PUSH]: { status: 504, body: { detail: "Upstream timed out" } } })
    await pushButton(page).click()
    await expect.poll(() => calls(page, PUSH)).toBe(1)
    await expect(notice(page)).toBeVisible()
    await expect(notice(page)).toContainText("Check HubSpot for it. Push stays off here so it can't be sent twice.")
    await expect(notice(page)).toBeFocused()
    await expect(pushButton(page)).toBeDisabled()
    await expect(page.getByText(/Pushed to HubSpot/)).toHaveCount(0)
    await expect(page.getByText("Upstream timed out")).toHaveCount(0)
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-assignment-push-unconfirmed.png` })
    await page.waitForTimeout(400)
    expect(await calls(page, PUSH)).toBe(1)
    const { scrollWidth, innerWidth } = await noHorizontalOverflow(page)
    expect(scrollWidth).toBeLessThanOrEqual(innerWidth + 1)
    expect(errors).toEqual([])
  })

  test("control: a refusal Core answered says nothing was pushed and Push stays available", async ({ page }) => {
    const errors = await open(page, { [PUSH]: { status: 403, body: { detail: "Pushing needs an admin" } } })
    await pushButton(page).click()
    await expect(page.getByText("Nothing was pushed")).toBeVisible()
    await expect(page.getByText("Pushing needs an admin")).toBeVisible()
    await expect(notice(page)).toHaveCount(0)
    await expect(pushButton(page)).toBeEnabled()
    expect(await calls(page, PUSH)).toBe(1)
    expect(errors).toEqual([])
  })

  test("a read Core refuses is shown as no access, not as a missing or demo assignment", async ({ page }, info) => {
    const errors = await open(page, { [READ]: { status: 403, body: { detail: "Not a member of this workspace" } } })
    const alert = page.getByRole("alert").filter({ hasText: "No access" })
    await expect(alert).toBeVisible()
    await expect(alert).toContainText("You don't have access to this assignment in this workspace")
    await expect(alert.getByRole("link", { name: "Back to assignments" })).toBeVisible()
    await expect(page.getByText("Assignment not found")).toHaveCount(0)
    await expect(pushButton(page)).toHaveCount(0)
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-assignment-read-denied.png` })
    expect(errors.filter((e) => !/403/.test(e))).toEqual([])
  })
})
