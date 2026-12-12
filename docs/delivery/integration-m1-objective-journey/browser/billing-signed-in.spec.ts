import fs from "node:fs"
import crypto, { randomUUID } from "node:crypto"
import { expect, test, type APIRequestContext, type Page } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../../../../e2e/helpers/auth"

// Signed-in Web billing page on the disposable stack. Billing states are driven by FIXTURE Stripe events
// (written here, signed with a disposable webhook secret) delivered to the registered backend webhook.
// No Stripe key: receipts (invoices) can only come from live Stripe, so none may appear.

type Local = { API_URL: string; ANON_KEY: string }
const local = JSON.parse(fs.readFileSync(process.env.MSP_LOCAL_CONFIG ?? "", "utf-8")) as Local
const backend = process.env.BILLING_BACKEND_URL ?? ""
const secret = process.env.BILLING_WEBHOOK_SECRET ?? ""
const shots = process.env.BILLING_SHOTS_DIR ?? ""
const evidencePath = process.env.BILLING_BROWSER_EVIDENCE ?? ""

test.beforeAll(() => {
  expect(local.API_URL).toBe("http://127.0.0.1:54321")
  expect(backend).toBe("http://127.0.0.1:8000")
  expect(secret.startsWith("whsec_disposable_")).toBeTruthy()
})

async function identity(request: APIRequestContext) {
  const email = `billing-${randomUUID()}@example.test`
  const password = randomUUID()
  const headers = { apikey: local.ANON_KEY }
  expect((await request.post(`${local.API_URL}/auth/v1/signup`, { headers, data: { email, password } })).ok()).toBeTruthy()
  const issued = await request.post(`${local.API_URL}/auth/v1/token?grant_type=password`, { headers, data: { email, password } })
  const token = (await issued.json()).access_token as string
  const orgs = await request.get(`${backend}/api/organizations`, { headers: { Authorization: `Bearer ${token}` } })
  const org = (await orgs.json()).organizations[0] as { id: string; name: string }
  return { email, password, org }
}

async function deliver(request: APIRequestContext, event: Record<string, unknown>) {
  const payload = JSON.stringify(event)
  const t = Math.floor(Date.now() / 1000)
  const sig = crypto.createHmac("sha256", secret).update(`${t}.${payload}`).digest("hex")
  const r = await request.post(`${backend}/api/webhooks/stripe`, {
    data: payload, headers: { "stripe-signature": `t=${t},v1=${sig}`, "content-type": "application/json" },
  })
  return { status: r.status(), body: await r.text() }
}

function subEvent(type: string, org: string, status: string, sub: string, cus: string, createdOffset = 0, cancelAtPeriodEnd = false) {
  const now = Math.floor(Date.now() / 1000)
  return {
    id: `evt_fixture_${randomUUID().replace(/-/g, "")}`, object: "event", type, created: now + createdOffset, livemode: false,
    data: { object: { id: sub, object: "subscription", customer: cus, status, current_period_start: now,
      current_period_end: now + 30 * 86400, cancel_at_period_end: cancelAtPeriodEnd, metadata: { org_id: org, plan_code: "node" },
      items: { object: "list", data: [{ quantity: 1, price: { id: "price_fixture_node" } }] } } },
  }
}

const main = (page: Page) => page.locator("main").first()

async function view(page: Page, label: string) {
  await page.goto("/settings/billing")
  await expect(main(page).getByText(/^(Payment pending|Active|Trial|Unavailable|Past due|Canceled)$/).first()).toBeVisible()
  await expect(main(page).getByText("Loading plan")).toHaveCount(0)
  await expect(main(page).getByText("No invoices yet").first()).toBeVisible()
  await page.waitForTimeout(1500)
  if (shots) await page.screenshot({ path: `${shots}/${label}.png`, fullPage: true })
  const text = (await main(page).innerText()).replace(/\s+/g, " ")
  return {
    label,
    paymentPending: await main(page).getByText("Payment pending").count(),
    active: await main(page).getByText("Active", { exact: true }).count(),
    trial: await main(page).getByText("Trial", { exact: true }).count(),
    unavailable: await main(page).getByText("Unavailable", { exact: true }).count(),
    paid: (text.match(/\bPaid\b/g) || []).length,
    renews: /\bRenews\b/.test(text),
    noInvoices: await main(page).getByText("No invoices yet").count(),
    trialBanner: await page.getByText(/on a free trial/i).count(),
    planEnds: /Your plan ends on/.test(text),
    autoRenewPending: /Auto renew starts once your payment is confirmed/.test(text),
    renewsAutomatically: /Renews automatically/.test(text),
    planHeading: (await main(page).locator("h1,h2,h3").first().innerText()).slice(0, 80),
  }
}

test("signed-in billing page: pending before confirmed, no premature Paid or receipt", async ({ browser, request }) => {
  const owner = await identity(request)
  const context = await browser.newContext()
  // Third-party tags never leave loopback in this check.
  await context.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  const page = await context.newPage()
  const consoleErrors: string[] = []
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text().slice(0, 300)) })
  page.on("pageerror", (e) => consoleErrors.push(e.message.slice(0, 300)))
  await loginWithPassword(page, owner.email, owner.password)
  await setSelectedOrg(page, owner.org.id, owner.org.name)
  const sub = `sub_fixture_${randomUUID().slice(0, 12)}`
  const cus = `cus_fixture_${randomUUID().slice(0, 12)}`
  const evidence: Record<string, unknown> = { deliveries: [] as unknown[] }
  const log = (k: string, v: unknown) => (evidence.deliveries as unknown[]).push({ k, v })

  const initial = await view(page, "0-initial")
  expect(initial.paymentPending).toBe(0)
  expect(initial.paid).toBe(0)

  log("pending", await deliver(request, subEvent("customer.subscription.created", owner.org.id, "incomplete", sub, cus)))
  const pending = await view(page, "1-pending")
  expect(pending.paymentPending).toBeGreaterThan(0)
  expect(pending.active).toBe(0)
  expect(pending.unavailable).toBe(0)
  expect(pending.paid).toBe(0)
  expect(pending.renews).toBe(false)
  expect(pending.planEnds).toBe(false)
  expect(pending.autoRenewPending).toBe(true)

  log("active", await deliver(request, subEvent("customer.subscription.updated", owner.org.id, "active", sub, cus)))
  log("invoice.paid", await deliver(request, {
    id: `evt_fixture_${randomUUID().replace(/-/g, "")}`, object: "event", type: "invoice.paid", created: Math.floor(Date.now() / 1000),
    livemode: false, data: { object: { id: `in_fixture_${randomUUID().slice(0, 12)}`, object: "invoice", customer: cus,
      subscription: sub, status: "paid", amount_paid: 7900, currency: "usd", number: "FIXTURE-0001", metadata: { org_id: owner.org.id } } },
  }))
  const confirmed = await view(page, "2-confirmed")
  expect(confirmed.active).toBeGreaterThan(0)
  expect(confirmed.paymentPending).toBe(0)
  expect(confirmed.unavailable).toBe(0)
  expect(confirmed.renews).toBe(true)
  expect(confirmed.noInvoices).toBeGreaterThan(0)
  expect(confirmed.planEnds).toBe(false)
  expect(confirmed.renewsAutomatically).toBe(true)

  // Confirmed scheduled cancellation keeps the cancellation copy.
  log("cancel-scheduled", await deliver(request, subEvent("customer.subscription.updated", owner.org.id, "active", sub, cus, 1, true)))
  const cancelScheduled = await view(page, "2b-cancel-scheduled")
  expect(cancelScheduled.active).toBeGreaterThan(0)
  expect(cancelScheduled.planEnds).toBe(true)
  expect(cancelScheduled.autoRenewPending).toBe(false)

  // Observation only (billing owner's out-of-order finding): an older incomplete event delivered last.
  log("late-incomplete", await deliver(request, subEvent("customer.subscription.updated", owner.org.id, "incomplete", sub, cus, -3600)))
  const late = await view(page, "3-after-late-older-event")

  Object.assign(evidence, { initial, pending, confirmed, cancelScheduled, late, consoleErrors })
  if (evidencePath) fs.writeFileSync(evidencePath, JSON.stringify(evidence, null, 2))
  console.log("EVIDENCE", JSON.stringify(evidence))
  // Blocked third-party requests are expected; any other console error is reported in the evidence.
  evidence.consoleErrorsOther = consoleErrors.filter((e) => !/ERR_BLOCKED_BY_CLIENT|ERR_TUNNEL_CONNECTION_FAILED/.test(e))
  if (evidencePath) fs.writeFileSync(evidencePath, JSON.stringify(evidence, null, 2))
})
