import { expect, test, type Page } from "@playwright/test"
import { installOverrides, persona } from "./fixtures"

/**
 * Web billing page on ISOLATED LOCAL FIXTURES (directive 7654148411). The input contract is Platform Integration's
 * disposable billing readback (7653972049): after a Stripe `incomplete` checkout, GET /api/billing returns
 * org_billing `billing_status: "pending"` while the subscription row is `inactive`; after the `active` event both
 * say active. The REAL settings/billing page is rendered through the /e2e/shots harness (billing-states shot).
 * No live provider and no receipt is inferred: the invoice list stays empty in every case.
 */
const PAGE = "/e2e/shots/billing-states"
const PERIOD_END = "2099-01-15T12:00:00Z"

const usage = {
  tier: "node",
  totals: { workflow_runs: 10, ai_tokens: 0, outputs: 2, research_lookups: 0, voice_minutes: 0, api_calls: 40 },
  weekly_totals: [0, 0, 0, 0, 0, 0, 0],
}

function overview(billingStatus: string | undefined, subscriptionStatus: string) {
  return {
    ...(billingStatus ? { billing_status: billingStatus } : {}),
    subscription: { tier: "node", status: subscriptionStatus, current_period_end: PERIOD_END, cancel_at_period_end: false },
    usage,
    invoices: [],
    payment_methods: [],
  }
}

async function open(page: Page, body: unknown, status = 200) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, { ...persona.smbOwner, "/api/billing": { status, body } })
  await page.goto(PAGE)
  return errors
}

const main = (page: Page) => page.locator("main").first()

test.describe("Billing page: canonical pending, active and unavailable states (fixtures, Integration readback 7653972049)", () => {
  test("pending payment reads 'Payment pending': not Unavailable, not Active or Paid, no renewal promised", async ({ page }) => {
    const errors = await open(page, overview("pending", "inactive"))
    await expect(main(page).getByText("Payment pending").first()).toBeVisible()
    await expect(main(page).getByText("Unavailable", { exact: true })).toHaveCount(0)
    await expect(main(page).getByText("Active", { exact: true })).toHaveCount(0)
    await expect(main(page).getByText(/\bPaid\b/)).toHaveCount(0)
    await expect(main(page).getByText(/Renews/)).toHaveCount(0)
    expect(errors).toEqual([])
  })

  test("confirmed subscription reads Active and states the renewal", async ({ page }) => {
    const errors = await open(page, overview("active", "active"))
    await expect(main(page).getByText("Active", { exact: true }).first()).toBeVisible()
    await expect(main(page).getByText(/^Renews /).first()).toBeVisible()
    await expect(main(page).getByText("Payment pending")).toHaveCount(0)
    await expect(main(page).getByText("Unavailable", { exact: true })).toHaveCount(0)
    expect(errors).toEqual([])
  })

  test("a genuinely unavailable state stays 'Unavailable', distinct from pending", async ({ page }) => {
    const errors = await open(page, overview(undefined, "inactive"))
    await expect(main(page).getByText("Unavailable", { exact: true }).first()).toBeVisible()
    await expect(main(page).getByText("Payment pending")).toHaveCount(0)
    await expect(main(page).getByText("Active", { exact: true })).toHaveCount(0)
    expect(errors).toEqual([])
  })
})
