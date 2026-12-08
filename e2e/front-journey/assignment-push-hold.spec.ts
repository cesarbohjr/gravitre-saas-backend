import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, noHorizontalOverflow, persona, type Overrides } from "./fixtures"

/**
 * An unconfirmed push stays held, ISOLATED LOCAL FIXTURES (no Core). Core's job record has no
 * identifier for a push attempt, so a later delivery time in it is shown but never releases the hold.
 * Every reload below brings back the fixture's original read, which has no push recorded, so a
 * hold that survives it can only come from the hold the page wrote before sending. A 409 is read
 * against Core's record: outcome_uncertain is held, a block is a refusal.
 */
const JOB = "job_shot_blocked"
const READ = `/api/agent-jobs/${JOB}`
const PUSH = `POST /api/assignments/${JOB}/push`
const HARNESS_NOISE =
  /net::ERR_BLOCKED_BY_CLIENT|Download the React DevTools|\[Fast Refresh\]|webpack-hmr|Failed to load resource|Encountered a script tag while rendering React component/

const finishedJob = (extra: Record<string, unknown> = {}) => ({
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
    ...extra,
  },
})

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => m.type() === "error" && !HARNESS_NOISE.test(m.text()) && errors.push(m.text()))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  await installOverrides(page, { ...persona.smbOwner, [READ]: { body: finishedJob() }, ...overrides })
  await page.goto("/e2e/shots/assignment-detail")
  return errors
}

const setReply = (page: Page, key: string, reply: { status?: number; body: unknown }) =>
  page.evaluate(([k, r]) => { (window as unknown as { __FJ: Record<string, unknown> }).__FJ[k as string] = r }, [key, reply] as const)
const pushButton = (page: Page) => page.getByRole("button", { name: "Push", exact: true })
const notice = (page: Page) => page.getByRole("status").filter({ hasText: "may or may not have been delivered" })

test.describe("Assignment: an unconfirmed push stays held", () => {
  test("no answer, then reload: still held, Push not offered, nothing sent again", async ({ page }, info) => {
    const errors = await open(page, { [PUSH]: { status: 504, body: { detail: "Upstream timed out" } } })
    await pushButton(page).click()
    await expect(notice(page)).toBeFocused()
    await page.reload()
    await expect(notice(page)).toBeVisible()
    await expect(notice(page)).toContainText("Check HubSpot for it. Push stays off here so it can't be sent twice.")
    await expect(pushButton(page)).toBeDisabled()
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-assignment-push-held-after-reload.png` })
    await page.waitForTimeout(400)
    expect(await calls(page, PUSH)).toBe(0) // counted per page load: nothing sent after the reload
    const { scrollWidth, innerWidth } = await noHorizontalOverflow(page)
    expect(scrollWidth).toBeLessThanOrEqual(innerWidth + 1)
    expect(errors).toEqual([])
  })

  test("a newer delivery time from Core is shown, but doesn't release the hold or send anything", async ({ page }, info) => {
    const errors = await open(page, { [PUSH]: { status: 504, body: { detail: "Upstream timed out" } } })
    await pushButton(page).click()
    await expect(notice(page)).toBeVisible()
    await page.reload()
    await expect.poll(() => calls(page, `GET ${READ}`)).toBe(1)
    await setReply(page, READ, { body: finishedJob({ push_status: "sent", pushed_at: "2026-12-08T07:10:00Z", push_destination: "HubSpot" }) })
    await page.waitForTimeout(5500) // SWR ignores focus for 5 s after a read
    await page.evaluate(() => window.dispatchEvent(new Event("focus")))
    await expect.poll(() => calls(page, `GET ${READ}`)).toBeGreaterThan(1)
    await expect(page.getByText(/^Gravitre recorded a delivery to HubSpot on .+\. It can't tell whether that was this push\.$/)).toBeVisible()
    await expect(pushButton(page)).toBeDisabled()
    await expect(notice(page)).toBeVisible()
    await expect(page.getByText(/^Last pushed to HubSpot on /)).toHaveCount(0)
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-assignment-push-held-newer-time.png` })
    // Still held in a second tab, and after another reload: nothing was released or sent.
    const other = await page.context().newPage()
    await installOverrides(other, { ...persona.smbOwner, [READ]: { body: finishedJob({ push_status: "sent", pushed_at: "2026-12-08T07:10:00Z" }) } })
    await other.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
    await other.goto("/e2e/shots/assignment-detail")
    await expect(notice(other)).toBeVisible()
    await expect(pushButton(other)).toBeDisabled()
    await page.reload()
    await expect(notice(page)).toBeVisible()
    await page.waitForTimeout(400)
    expect(await calls(page, PUSH)).toBe(0)
    expect(await calls(other, PUSH)).toBe(0)
    expect(errors).toEqual([])
  })

  test("an older or equivalent delivery time from Core keeps it held", async ({ page }, info) => {
    const errors = await open(page, {
      [READ]: { body: finishedJob({ push_status: "sent", pushed_at: "2026-12-05T07:00:00Z" }) },
      [PUSH]: { status: 504, body: { detail: "Upstream timed out" } },
    })
    await pushButton(page).click()
    await expect(notice(page)).toBeVisible()
    await page.reload()
    // The 5 s focus window starts at the page's own read after the reload, not at the reload.
    await expect.poll(() => calls(page, `GET ${READ}`)).toBe(1)
    await setReply(page, READ, { body: finishedJob({ push_status: "sent", pushed_at: "2026-12-01T07:00:00Z" }) })
    await page.waitForTimeout(5500) // SWR ignores focus for 5 s after a read
    await page.evaluate(() => window.dispatchEvent(new Event("focus")))
    await expect.poll(() => calls(page, `GET ${READ}`)).toBeGreaterThan(1)
    await expect(pushButton(page)).toBeDisabled()
    await setReply(page, READ, { body: finishedJob({ push_status: "sent", pushed_at: "2026-12-05T09:00:00+02:00" }) })
    await page.waitForTimeout(5500)
    await page.evaluate(() => window.dispatchEvent(new Event("focus")))
    await expect.poll(() => calls(page, `GET ${READ}`)).toBeGreaterThan(2)
    await expect(pushButton(page)).toBeDisabled()
    await expect(notice(page)).toBeVisible()
    await expect(page.getByText(/^Last pushed to HubSpot on /)).toHaveCount(0)
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-assignment-push-held-older-time.png` })
    expect(errors).toEqual([])
  })

  test("a 409 Core recorded as outcome_uncertain is held, not called nothing pushed", async ({ page }, info) => {
    const errors = await open(page, { [PUSH]: { status: 409, delayMs: 800, body: { detail: "The push to HubSpot may have gone through before the connection dropped. Check HubSpot before pushing again so it is not sent twice." } } })
    await pushButton(page).click()
    // Core writes its outcome_uncertain record before answering 409.
    await setReply(page, READ, { body: finishedJob({ push_status: "outcome_uncertain", push_attempted_at: "2026-12-08T07:10:00Z" }) })
    await expect(notice(page)).toBeFocused()
    await expect(pushButton(page)).toBeDisabled()
    await expect(page.getByText("Nothing was pushed")).toHaveCount(0)
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-assignment-push-409-uncertain.png` })
    expect(await calls(page, PUSH)).toBe(1)
    expect(errors).toEqual([])
  })

  test("control: a 409 Core blocked the push for is a refusal, and Push stays available after a reload", async ({ page }) => {
    const errors = await open(page, { [PUSH]: { status: 409, body: { detail: "Approve this output before pushing it." } } })
    await pushButton(page).click()
    await expect(page.getByText("Nothing was pushed")).toBeVisible()
    await expect(notice(page)).toHaveCount(0)
    await page.reload()
    await expect(pushButton(page)).toBeEnabled()
    expect(errors).toEqual([])
  })
})
