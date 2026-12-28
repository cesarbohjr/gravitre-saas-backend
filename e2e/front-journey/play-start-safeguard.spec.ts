import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, noHorizontalOverflow, ORG, persona, type Overrides } from "./fixtures"

/**
 * SMB first governed Play: a start the Front couldn't confirm stays held across a reload, and no
 * start leaves the browser unless that safeguard was saved first. ISOLATED LOCAL FIXTURES (no Core):
 * shapes follow parsePlayRunHandoff / readScopedPlayInstallation; no run is claimed that the
 * fixture doesn't state.
 */
const KEY = "first-play"
const INSTALL_ID = "11111111-1111-4111-8111-111111111111"
const START = `POST /api/plays/${KEY}/runs`
const HOLDS_PREFIX = "gravitre:play-start-holds:"
const HARNESS_NOISE =
  /net::ERR_BLOCKED_BY_CLIENT|Download the React DevTools|\[Fast Refresh\]|webpack-hmr|Failed to load resource|Encountered a script tag while rendering React component/

const reads: Overrides = {
  [`/api/plays/${KEY}/readiness`]: { body: {
    play: { key: KEY, name: "Recover stalled renewals", objective: "Bring stalled renewals back into motion.", version: "1" },
    readiness: { observe_ready: true, recommend_ready: true, act_with_approval_ready: true, blockers: [] },
    workflowBindings: [], workflowBindingCount: 1,
  } },
  [`/api/plays/${KEY}/installation`]: { body: { installation: {
    id: INSTALL_ID, orgId: ORG, environmentName: "production", playKey: KEY, goalId: null, operatingMode: "ACT WITH APPROVAL", status: "ready",
  } } },
  [`/api/plays/${KEY}/outcomes`]: { body: { outcomes: [] } },
}
const confirmed = { body: {
  executionAuthority: "canonical_workflow_runtime", operatingMode: "ACT WITH APPROVAL", status: "awaiting_approval",
  playRunId: "22222222-2222-4222-8222-222222222222",
  workflowRuns: [{ runId: "33333333-3333-4333-8333-333333333333", approvalRequired: true, status: "pending_approval" }],
} }

async function open(page: Page, overrides: Overrides, deniedStorage = false) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => m.type() === "error" && !HARNESS_NOISE.test(m.text()) && errors.push(m.text()))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  if (deniedStorage) {
    await page.addInitScript((prefix) => {
      const native = Storage.prototype.setItem
      Storage.prototype.setItem = function (key: string, value: string) {
        if (key.startsWith(prefix)) throw new DOMException("Storage refused", "SecurityError")
        return native.call(this, key, value)
      }
    }, HOLDS_PREFIX)
  }
  await installOverrides(page, { ...persona.smbOwner, ...reads, ...overrides })
  await page.goto(`/e2e/shots/play-detail/${KEY}`)
  return errors
}
const runButton = (page: Page) => page.getByRole("button", { name: /Run play|Starting/ })

test.describe("SMB first governed Play: start safeguard", () => {
  test("control: a confirmed start sends once and links the approval", async ({ page }) => {
    const errors = await open(page, { [START]: confirmed })
    await runButton(page).click()
    await expect(page.getByRole("link", { name: "Review approval", exact: true })).toBeVisible()
    expect(await calls(page, START)).toBe(1)
    await expect(runButton(page)).toBeEnabled()
    expect(errors).toEqual([])
  })

  test("an unanswered start stays held after a reload; Run play stays off; nothing retries", async ({ page }, info) => {
    const errors = await open(page, { [START]: { status: 504, body: { detail: "Gateway timeout" } } })
    await runButton(page).click()
    const held = page.getByRole("alert").filter({ hasText: "The Play start could not be confirmed." })
    await expect(held).toBeVisible()
    await page.reload()
    await expect(held).toBeVisible()
    await expect(runButton(page)).toBeDisabled()
    await page.waitForTimeout(400)
    expect(await calls(page, START)).toBe(0) // counters reset on reload: no start after it
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-play-start-held-after-reload.png` })
    const { scrollWidth, innerWidth } = await noHorizontalOverflow(page)
    expect(scrollWidth).toBeLessThanOrEqual(innerWidth + 1)
    expect(errors.filter((e) => !/504/.test(e))).toEqual([])
  })

  test("denied storage: zero starts, said in place with focus", async ({ page }) => {
    const errors = await open(page, { [START]: confirmed }, true)
    await runButton(page).click()
    const note = page.getByRole("status").filter({ hasText: /^Nothing was started/ })
    await expect(note).toHaveText("Nothing was started. This browser couldn't save the start safeguard.")
    await expect(note).toBeFocused()
    await page.waitForTimeout(400)
    expect(await calls(page, START)).toBe(0)
    expect(errors).toEqual([])
  })
})
