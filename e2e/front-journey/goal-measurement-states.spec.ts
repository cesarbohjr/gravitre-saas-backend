import { expect, test, type Page } from "@playwright/test"
import { goalProgress, installOverrides, persona } from "./fixtures"

/**
 * Goal measurement states (directive 7656536360 item 4) on ISOLATED LOCAL FIXTURES. Counts are Core's consumer
 * example (907b6b3c1, docs/delivery/goal-progress-read-contract.md): one action owing five measurements.
 * Pending, final no-credit and credited are shown as separate states and never added together; an older
 * response without the per-measurement fields stays readable per action.
 */
const HARNESS_NOISE =
  /net::ERR_BLOCKED_BY_CLIENT|Download the React DevTools|\[Fast Refresh\]|webpack-hmr|Failed to load resource|Encountered a script tag while rendering React component/
const PROGRESS = "/api/goals/objectives/goal_overdue/progress"

async function open(page: Page, counts: Record<string, number>) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => m.type() === "error" && !HARNESS_NOISE.test(m.text()) && errors.push(m.text()))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  const base = goalProgress({ attributed: {}, status: "available" })
  const body = { ...base, ...counts, linkedRecords: { status: "available", truncated: false, runs: [] } }
  await installOverrides(page, { ...persona.smbOwner, [PROGRESS]: { body } })
  await page.goto("/e2e/shots/goal-detail")
  await expect(page.getByRole("heading", { level: 1, name: /Resolve 95% of priority tickets/ })).toBeVisible()
  return errors
}

const stat = (page: Page, label: string) => page.locator(".gl-stats > div").filter({ has: page.getByText(label, { exact: true }) })

const CASES = [
  {
    name: "partial: 4 of 5 verified, one measurement undecided",
    counts: { actionsAwaitingVerification: 1, measurementsAwaitingVerification: 1, measurementsClosedWithoutCredit: 0 },
    pending: ["Measurements still being confirmed", "1"],
    closed: "0",
    next: "1 measurement is still being confirmed",
  },
  {
    name: "terminal no-credit: window closed, nothing pending",
    counts: { actionsAwaitingVerification: 0, measurementsAwaitingVerification: 0, measurementsClosedWithoutCredit: 2 },
    pending: ["Measurements still being confirmed", "0"],
    closed: "2",
    next: null,
  },
  {
    name: "fully credited",
    counts: { actionsAwaitingVerification: 0, measurementsAwaitingVerification: 0, measurementsClosedWithoutCredit: 0 },
    pending: ["Measurements still being confirmed", "0"],
    closed: "0",
    next: null,
  },
  {
    name: "older response without per-measurement fields",
    counts: { actionsAwaitingVerification: 1 },
    pending: ["Done, awaiting confirmation", "1"],
    closed: null,
    next: "1 action is still being confirmed",
  },
] as const

for (const c of CASES) {
  test(`Goal measurement state, ${c.name}`, async ({ page }) => {
    const errors = await open(page, c.counts)
    await expect(stat(page, c.pending[0]).locator("dd")).toHaveText(c.pending[1])
    if (c.closed === null) await expect(stat(page, "Closed without credit")).toHaveCount(0)
    else await expect(stat(page, "Closed without credit").locator("dd")).toHaveText(c.closed)
    if (c.next) await expect(page.locator(".gl-next").first()).toContainText(c.next)
    else await expect(page.locator(".gl-next").first()).not.toContainText("still being confirmed")
    // Never summed: no stat shows pending + closed as one number.
    await expect(page.locator(".gl-stats")).not.toContainText(/awaiting.*closed|closed.*awaiting/i)
    expect(errors).toEqual([])
  })
}

/**
 * Directive 7660431975: after an ordinary reload, a response that mixes credited, still-being-confirmed and
 * closed-without-credit measurements keeps each state separate, and credit shows only as the Goal's own metric.
 * The default linked records carry an approved approval, completed runs and an execution receipt; none of that
 * is credit. The zero-credit control proves the number comes from `attributedToObjective` alone.
 * Scope: isolated local fixtures; the signed-in seeded readback (7658067309) is a reference, not this test.
 */
const OTHER_KEY_CREDIT = 37
const MIXED = { actionsAwaitingVerification: 1, measurementsAwaitingVerification: 1, measurementsClosedWithoutCredit: 2 }

async function openMixed(page: Page, credit: number) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => m.type() === "error" && !HARNESS_NOISE.test(m.text()) && errors.push(m.text()))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  // Credit for a key that isn't the Goal's metric must not surface anywhere; linked records keep the fixture's
  // approved approval, completed runs and receipt.
  const body = { ...goalProgress({ attributed: { sla_met_pct: credit, tickets_reopened: OTHER_KEY_CREDIT }, status: "available" }), ...MIXED }
  await installOverrides(page, { ...persona.smbOwner, [PROGRESS]: { body } })
  await page.goto("/e2e/shots/goal-detail")
  return errors
}

async function expectSeparate(page: Page, credit: number) {
  await expect(page.getByRole("heading", { level: 1, name: /Resolve 95% of priority tickets/ })).toBeVisible()
  const confirmed = stat(page, "Confirmed from this goal’s Plays").locator("dd")
  await expect(confirmed).toHaveText(new RegExp(`^${credit}(?!\\d)`))
  await expect(confirmed).not.toHaveText(/Unknown|Incomplete/)
  await expect(stat(page, "Measurements still being confirmed").locator("dd")).toHaveText("1")
  await expect(stat(page, "Closed without credit").locator("dd")).toHaveText("2")
  // Never summed (no stat reads 1 + 2 = 3), and the other key's 37 appears nowhere.
  await expect(page.locator(".gl-stats")).not.toContainText(/awaiting.*closed|closed.*awaiting/i)
  await expect(page.locator(".gl-stats dd").filter({ hasText: /^3$/ })).toHaveCount(0)
  await expect(page.locator("main")).not.toContainText(String(OTHER_KEY_CREDIT))
  await expect(page.getByText("Confirmed from this goal:")).toHaveCount(0)
}

for (const credit of [2, 0]) {
  test(`Goal measurement state after reload, mixed with ${credit === 0 ? "zero credit (control)" : `${credit} credited`}`, async ({ page }) => {
    const errors = await openMixed(page, credit)
    await expectSeparate(page, credit)
    await page.reload()
    await expectSeparate(page, credit)
    expect(errors).toEqual([])
  })
}
