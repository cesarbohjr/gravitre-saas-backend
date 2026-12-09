import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, noHorizontalOverflow, persona, type Overrides } from "./fixtures"

/**
 * No push leaves the browser unless its safeguard (the hold that keeps Push from being offered
 * again after a reload) was saved first, ISOLATED LOCAL FIXTURES (no Core). Denied storage, a full
 * store and a workspace switch before send each send nothing and say so in place.
 */
const JOB = "job_shot_blocked"
const READ = `/api/agent-jobs/${JOB}`
const PUSH = `POST /api/assignments/${JOB}/push`
const HOLDS_PREFIX = "gravitre:assignment-push-holds:"
const HARNESS_NOISE =
  /net::ERR_BLOCKED_BY_CLIENT|Download the React DevTools|\[Fast Refresh\]|webpack-hmr|Failed to load resource|Encountered a script tag while rendering React component/

const finishedJob = {
  jobId: JOB, kind: "agent_task", status: "completed", sessionId: null, attempts: 1, error: null,
  createdAt: "2026-12-08T07:00:00Z", finishedAt: "2026-12-08T07:05:00Z",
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

async function open(page: Page, overrides: Overrides, storageFailure?: "SecurityError" | "QuotaExceededError") {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => m.type() === "error" && !HARNESS_NOISE.test(m.text()) && errors.push(m.text()))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  if (storageFailure) {
    // Only the safeguard's own key fails, as a full or denied store would for a new write.
    await page.addInitScript(([prefix, name]) => {
      const native = Storage.prototype.setItem
      Storage.prototype.setItem = function (key: string, value: string) {
        if (key.startsWith(prefix)) throw new DOMException("Storage refused", name)
        return native.call(this, key, value)
      }
    }, [HOLDS_PREFIX, storageFailure] as const)
  }
  await installOverrides(page, { ...persona.smbOwner, [READ]: { body: finishedJob }, ...overrides })
  await page.goto("/e2e/shots/assignment-detail")
  return errors
}

const pushButton = (page: Page) => page.getByRole("button", { name: "Push", exact: true })
const notSent = (page: Page) => page.getByRole("status").filter({ hasText: /^Nothing was sent/ })

test.describe("Assignment: no push without a saved safeguard", () => {
  test("control: working storage saves the safeguard, then sends one push", async ({ page }) => {
    const errors = await open(page, { [PUSH]: { body: { ok: true, destination: "HubSpot" } } })
    await pushButton(page).click()
    await expect.poll(() => calls(page, PUSH)).toBe(1)
    await expect(page.getByText("Pushed to HubSpot")).toBeVisible()
    await expect(notSent(page)).toHaveCount(0)
    expect(errors).toEqual([])
  })

  for (const failure of ["SecurityError", "QuotaExceededError"] as const) {
    test(`${failure === "SecurityError" ? "denied storage" : "a quota error"}: zero POSTs, said in place with focus`, async ({ page }, info) => {
      const errors = await open(page, { [PUSH]: { body: { ok: true, destination: "HubSpot" } } }, failure)
      await pushButton(page).click()
      await expect(notSent(page)).toHaveText("Nothing was sent. This browser couldn't save the delivery safeguard.")
      await expect(notSent(page)).toBeFocused()
      await page.waitForTimeout(400)
      expect(await calls(page, PUSH)).toBe(0)
      await expect(page.getByText(/Pushed to HubSpot|may or may not have been delivered/)).toHaveCount(0)
      if (failure === "QuotaExceededError") await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-assignment-push-safeguard-not-saved.png` })
      const { scrollWidth, innerWidth } = await noHorizontalOverflow(page)
      expect(scrollWidth).toBeLessThanOrEqual(innerWidth + 1)
      expect(errors).toEqual([])
    })
  }

  test("a workspace switch before send: zero POSTs, said in place", async ({ page }) => {
    const errors = await open(page, { [PUSH]: { body: { ok: true, destination: "HubSpot" } } })
    await expect(pushButton(page)).toBeEnabled()
    // Same tab: the selection changes in storage before the click, so this page's workspace is stale.
    await page.evaluate(() => window.localStorage.setItem("gravitre:selectedEnvironment", "staging"))
    await pushButton(page).click()
    await expect(notSent(page)).toHaveText("Nothing was sent, because your workspace or environment changed.")
    await page.waitForTimeout(400)
    expect(await calls(page, PUSH)).toBe(0)
    expect(await page.evaluate((p) => Object.keys(window.localStorage).filter((k) => k.startsWith(p)).length, HOLDS_PREFIX)).toBe(0)
    expect(errors).toEqual([])
  })
})
