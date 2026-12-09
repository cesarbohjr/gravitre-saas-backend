import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, me, MSP_ORG, ORG, scopes, selectWorkspaceInThisTab, setReplies, type Overrides } from "./fixtures"

/**
 * Settings > Clients (MSP partner program), route-specific, on ISOLATED LOCAL FIXTURES. Response shapes
 * follow lib/msp-program.ts (GET /api/msp/program and /clients). Core still authorizes every write;
 * this proves the page never shows one workspace's clients, prices or billing controls in another,
 * never applies a late answer for the previous workspace, and shows a refusal as Core states it.
 */
const PAGE = "/e2e/shots/settings-clients"
const MSP = { id: MSP_ORG, name: "Harbor MSP" }
const NORTHWIND = { id: ORG, name: "Northwind Logistics" }
const CLIENT = "Acme Dental"

const wholesale = { status: "ready", stripe_configured: true, configured_tiers: ["control"], message: null }
const partnerOverview = {
  org: { id: MSP_ORG, name: MSP.name, account_type: "msp" }, role: "owner", is_msp: true, can_manage: true, can_enroll: false,
  wholesale, billing_account: { status: "active", current_period_end: null, cancel_at_period_end: false }, managed_by: null, pending_request: null,
}
const memberOverview = {
  org: { id: ORG, name: NORTHWIND.name, account_type: "standard" }, role: "member", is_msp: false, can_manage: false, can_enroll: false,
  wholesale, billing_account: null, managed_by: null, pending_request: null,
}
const clientList = {
  clients: [{
    id: "rel-1", client_org_id: "00000000-0000-0000-0000-0000000000c1", name: CLIENT, plan_code: "control", plan_name: "Control",
    list_price_usd: 99, status: "active", origin: "created", access_level: "full", resale_price_cents: 14900, resale_interval: "month",
    resale_currency: "usd", resale_monthly_cents: 14900, wholesale_monthly_cents: 7900, margin_monthly_cents: 7000,
    approved_at: "2026-11-01T00:00:00Z", created_at: "2026-11-01T00:00:00Z", can_open: true, members: 4, usage: null,
    health: { label: "healthy", org_status: "active", billing_status: "active" },
  }],
  totals: { wholesale_monthly_cents: 7900, resale_monthly_cents: 14900, margin_monthly_cents: 7000, active_clients: 1, complete: true },
  period: { start: "2026-12-01", end: "2026-12-31" }, wholesale, truncated: false,
}
const ownerInMsp: Overrides = {
  "/api/settings/lite-membership": { body: { is_admin: true } },
  "/api/auth/me": { body: me("owner", { orgId: MSP_ORG, organizations: [{ id: MSP_ORG, role: "owner" }, { id: ORG, role: "member" }] }) },
  "/api/organizations": { body: { organizations: [{ id: MSP_ORG, name: MSP.name, role: "owner" }, { id: ORG, name: NORTHWIND.name, role: "member" }] } },
  "/api/msp/program": { body: partnerOverview },
  "/api/msp/program/clients": { body: clientList },
}

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, overrides)
  await page.goto(PAGE)
  return errors
}
const clientRow = (page: Page) => page.getByText(CLIENT, { exact: true })
const syncBilling = (page: Page) => page.getByRole("button", { name: "Sync billing" })

test.describe("MSP Clients follow the selected workspace (fixtures)", () => {
  test("a member of a workspace that isn't a partner sees why, with no join control", async ({ page }) => {
    const errors = await open(page, { ...ownerInMsp, "/api/auth/me": { body: me("member") }, "/api/msp/program": { body: memberOverview } })
    await expect(page.getByText("Only the workspace owner can join the partner program.")).toBeVisible()
    await expect(page.getByRole("button", { name: "Join the partner program" })).toHaveCount(0)
    expect(errors).toEqual([])
  })

  test("another tab switches the workspace: this tab drops the partner's clients and billing, and asks again for the new one", async ({ page }) => {
    const errors = await open(page, ownerInMsp)
    await expect(clientRow(page).first()).toBeVisible()
    await expect(syncBilling(page)).toBeVisible()
    // Core's answer for Northwind takes a moment; nothing from Harbor MSP may stand in for it.
    await setReplies(page, { "/api/msp/program": { body: memberOverview, delayMs: 1500 } })
    await selectWorkspaceInThisTab(page, NORTHWIND)
    await expect(clientRow(page)).toHaveCount(0)
    await expect(syncBilling(page)).toHaveCount(0)
    await expect(page.getByText("Only the workspace owner can join the partner program.")).toBeVisible()
    expect((await scopes(page, "GET /api/msp/program")).at(-1), "the partner program was asked for the new workspace").toEqual({ org: ORG, env: expect.anything() })
    expect(errors).toEqual([])
  })

  test("a late client list for the previous workspace is never shown in the new one", async ({ page }) => {
    const errors = await open(page, { ...ownerInMsp, "/api/msp/program/clients": { body: clientList, delayMs: 2000 } })
    await expect(page.getByRole("button", { name: "Add client" }).first()).toBeVisible()
    await setReplies(page, { "/api/msp/program": { body: memberOverview } })
    await selectWorkspaceInThisTab(page, NORTHWIND)
    await expect(page.getByText("Only the workspace owner can join the partner program.")).toBeVisible()
    // The Harbor MSP list arrives after the switch.
    await page.waitForTimeout(2500)
    await expect(clientRow(page)).toHaveCount(0)
    expect(errors).toEqual([])
  })

  test("a refused billing sync shows Core's reason and isn't retried", async ({ page }) => {
    const errors = await open(page, { ...ownerInMsp, "POST /api/msp/program/billing/sync": { status: 403, body: { detail: "Only owners and admins can manage billing." } } })
    await syncBilling(page).click()
    await expect(page.getByText("Only owners and admins can manage billing.")).toBeVisible()
    await page.waitForTimeout(500)
    expect(await calls(page, "POST /api/msp/program/billing/sync")).toBe(1)
    expect(errors).toEqual([])
  })
})
