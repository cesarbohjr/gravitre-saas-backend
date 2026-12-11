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
/** Partner-program reads (overview, client list, billed-by...) the page has sent since it loaded. */
const mspReads = (page: Page) =>
  page.evaluate(() => (window as unknown as { __FJ_CALLS: string[] }).__FJ_CALLS.filter((c) => c.startsWith("GET /api/msp/")).length)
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

  test("opened from desktop for another workspace: no join, add or billing control until the workspace matches", async ({ page }) => {
    const errors: string[] = []
    page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
    await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
    await installOverrides(page, ownerInMsp)
    await page.goto(`${PAGE}?ws=00000000-0000-0000-0000-0000000000bb&env=production`)
    await expect(page.getByTestId("msp-clients-link-locked")).toBeVisible()
    await expect(page.getByRole("button", { name: "Add client" })).toHaveCount(0)
    await expect(syncBilling(page)).toHaveCount(0)
    await expect(clientRow(page)).toHaveCount(0)
    await page.waitForTimeout(500)
    expect(await mspReads(page), "no partner-program read is mounted, page or top bar").toBe(0)
    // Opening the workspace menu (the shared navigation's only partner-program read) still reads nothing here.
    const menu = page.getByTestId("workspace-identity")
    if (await menu.isVisible()) {
      await menu.click()
      await page.waitForTimeout(500)
      await page.keyboard.press("Escape")
    }
    expect(await mspReads(page), "nothing read from the workspace menu either").toBe(0)
    // The same link for the workspace that is active here opens the page as usual, and reads resume.
    await page.goto(`${PAGE}?ws=${MSP_ORG}&env=production`)
    await expect(page.getByRole("button", { name: "Add client" }).first()).toBeVisible()
    await expect(page.getByTestId("msp-clients-link-locked")).toHaveCount(0)
    expect(await calls(page, "GET /api/msp/program")).toBeGreaterThan(0)
    expect(await calls(page, "POST /api/msp/program/clients")).toBe(0)
    expect(errors).toEqual([])
  })

  test("a create with no answer (503) is held: one POST, Create paused, the hold survives a reload", async ({ page }) => {
    const errors = await open(page, { ...ownerInMsp, "POST /api/msp/program/clients": { status: 503, body: { detail: "Service unavailable" } } })
    await page.getByRole("button", { name: "Add client" }).first().click()
    await page.getByLabel("Client name").fill("Harbor Clinic")
    await page.getByRole("button", { name: "Create workspace" }).click()
    const held = page.getByTestId("msp-create-held")
    await expect(held).toContainText("We couldn't confirm whether Harbor Clinic was created.")
    await expect(held.getByRole("link", { name: "Settings › Organizations" })).toBeVisible()
    await page.getByRole("button", { name: "Add client" }).first().click()
    await page.getByLabel("Client name").fill("Harbor Clinic")
    await expect(page.getByRole("button", { name: "Create workspace" })).toBeDisabled()
    await page.getByRole("button", { name: "Cancel" }).click()
    await page.waitForTimeout(500)
    // The harness counts calls in the page, so count before reloading.
    expect(await calls(page, "POST /api/msp/program/clients"), "never retried").toBe(1)
    await page.reload()
    await expect(page.getByTestId("msp-create-held")).toBeVisible()
    await page.waitForTimeout(500)
    expect(await calls(page, "POST /api/msp/program/clients"), "nothing sent after the reload").toBe(0)
    expect(errors).toEqual([])
  })

  test("a refused create says nothing was created and isn't held", async ({ page }) => {
    const errors = await open(page, { ...ownerInMsp, "POST /api/msp/program/clients": { status: 403, body: { detail: "Only owners can add clients." } } })
    await page.getByRole("button", { name: "Add client" }).first().click()
    await page.getByLabel("Client name").fill("Harbor Clinic")
    await page.getByRole("button", { name: "Create workspace" }).click()
    await expect(page.getByText("Only owners can add clients. Nothing was created.")).toBeVisible()
    await expect(page.getByTestId("msp-create-held")).toHaveCount(0)
    expect(await calls(page, "POST /api/msp/program/clients")).toBe(1)
    expect(errors).toEqual([])
  })

  test("a same-name client appearing in the list doesn't release the hold: the person confirms it", async ({ page }) => {
    const errors = await open(page, { ...ownerInMsp, "POST /api/msp/program/clients": { status: 503, body: { detail: "Service unavailable" } } })
    await page.getByRole("button", { name: "Add client" }).first().click()
    await page.getByLabel("Client name").fill("Harbor Clinic")
    await page.getByRole("button", { name: "Create workspace" }).click()
    await expect(page.getByTestId("msp-create-held")).toBeVisible()
    const harbor = { ...clientList.clients[0], id: "rel-2", client_org_id: "00000000-0000-0000-0000-0000000000c2", name: "Harbor Clinic", created_at: new Date().toISOString() }
    await setReplies(page, { "/api/msp/program/clients": { body: { ...clientList, clients: [...clientList.clients, harbor] } } })
    await page.getByRole("button", { name: "Check the list again" }).click()
    await expect(page.getByTestId("msp-create-held-candidate")).toContainText("If that's the one you submitted, confirm it.")
    await page.reload()
    // Still held after a reload: a name match is not confirmation. (Replies live in the page, so set them again.)
    await expect(page.getByTestId("msp-create-held")).toBeVisible()
    await setReplies(page, { "/api/msp/program/clients": { body: { ...clientList, clients: [...clientList.clients, harbor] } } })
    await page.getByRole("button", { name: "Check the list again" }).click()
    await expect(page.getByTestId("msp-create-held-candidate")).toBeVisible()
    await page.getByRole("button", { name: "That's the one" }).click()
    await expect(page.getByTestId("msp-create-held")).toHaveCount(0)
    expect(await calls(page, "POST /api/msp/program/clients"), "nothing sent after the reload").toBe(0)
    expect(errors).toEqual([])
  })

  test("a create answered with a conflict (409) is held, not called 'nothing was created'", async ({ page }) => {
    const errors = await open(page, { ...ownerInMsp, "POST /api/msp/program/clients": { status: 409, body: { detail: "Conflict" } } })
    await page.getByRole("button", { name: "Add client" }).first().click()
    await page.getByLabel("Client name").fill("Harbor Clinic")
    await page.getByRole("button", { name: "Create workspace" }).click()
    await expect(page.getByTestId("msp-create-held")).toContainText("We couldn't confirm whether Harbor Clinic was created.")
    await expect(page.getByText("Nothing was created.")).toHaveCount(0)
    expect(await calls(page, "POST /api/msp/program/clients")).toBe(1)
    expect(errors).toEqual([])
  })
})
