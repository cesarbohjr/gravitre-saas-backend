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

function overview(billingStatus: string | undefined, subscriptionStatus: string, cancelAtPeriodEnd = false) {
  return {
    ...(billingStatus ? { billing_status: billingStatus } : {}),
    subscription: { tier: "node", status: subscriptionStatus, current_period_end: PERIOD_END, cancel_at_period_end: cancelAtPeriodEnd },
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
const autoRenewCard = (page: Page) => main(page).locator(".bl-renew")

test.describe("Billing page: canonical pending, active and unavailable states (fixtures, Integration readback 7653972049)", () => {
  test("pending payment reads 'Payment pending': not Unavailable, not Active or Paid, no renewal promised", async ({ page }) => {
    const errors = await open(page, overview("pending", "inactive"))
    await expect(main(page).getByText("Payment pending").first()).toBeVisible()
    await expect(main(page).getByText("Unavailable", { exact: true })).toHaveCount(0)
    await expect(main(page).getByText("Active", { exact: true })).toHaveCount(0)
    await expect(main(page).getByText(/\bPaid\b/)).toHaveCount(0)
    await expect(main(page).getByText(/Renews/)).toHaveCount(0)
    // Auto renew card (Integration 7654802470): a pending payment is not a cancellation and has no renewal date yet.
    await expect(autoRenewCard(page)).toContainText("Auto renew starts once your payment is confirmed.")
    await expect(autoRenewCard(page)).not.toContainText(/plan ends|Turn this back on|January|2099/)
    const toggle = autoRenewCard(page).getByRole("switch", { name: "Auto renew" })
    await expect(toggle).toHaveAttribute("aria-checked", "false")
    await expect(toggle).toBeDisabled()
    expect(errors).toEqual([])
  })

  test("a confirmed scheduled cancellation keeps the cancellation copy", async ({ page }) => {
    const errors = await open(page, overview("active", "active", true))
    await expect(autoRenewCard(page)).toContainText(/Your plan ends on January 1[45], 2099\. Turn this back on any time before then\./)
    await expect(autoRenewCard(page)).not.toContainText("payment is confirmed")
    await expect(autoRenewCard(page).getByRole("switch", { name: "Auto renew" })).toHaveAttribute("aria-checked", "false")
    await expect(main(page).getByText("Payment pending")).toHaveCount(0)
    expect(errors).toEqual([])
  })

  test("confirmed subscription reads Active and states the renewal", async ({ page }) => {
    const errors = await open(page, overview("active", "active"))
    await expect(main(page).getByText("Active", { exact: true }).first()).toBeVisible()
    await expect(main(page).getByText(/^Renews /).first()).toBeVisible()
    await expect(autoRenewCard(page)).toContainText(/^Auto renewRenews automatically on /)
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
