import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Agents, admin role journey: Agent detail > Governance > Connector tool permissions on ISOLATED LOCAL
 * FIXTURES. A member is told admin access is required and no grant is read; an admin who grants or revokes
 * access and gets no answer is told the result couldn't be confirmed and the grants are read back (one write,
 * never resent), and Core's refusal says nothing changed. Core enforces org-admin authorization; this proves
 * what the page shows and sends.
 */
const PAGE = "/e2e/shots/agent-detail"
const LIST = "/api/agents/agt_lead_triage/tool-permissions"
const GRANT = `PUT ${LIST}`
const REVOKE = `DELETE ${LIST}/grant-1`
const GRANTS = [{
  id: "grant-1", agentId: "agt_lead_triage", connectorId: "con_hubspot", connectorType: "HubSpot",
  scopes: ["contacts.read"], grantedBy: "shot-user", grantedAt: "2026-12-01T00:00:00Z", expiresAt: "2099-01-01T00:00:00Z",
}]
const ACTIVE = { connectors: [{ id: "con_hubspot", name: "HubSpot", vendor: "hubspot", status: "active", environment: "production" }] }

async function open(page: Page, overrides: Overrides, who: Overrides = persona.enterpriseAdmin) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  // The fixture page has no Agents confirm host, so confirmDialog uses the browser's confirm: accept it.
  page.on("dialog", (dialog) => void dialog.accept())
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, { ...who, [LIST]: { body: GRANTS }, "/api/connectors": { body: ACTIVE }, ...overrides })
  await page.goto(PAGE)
  await page.getByRole("tab", { name: "Governance" }).click()
  return errors
}
const panel = (page: Page) => page.getByRole("region", { name: "Connector tool permissions" })

async function revokeHubspot(page: Page) {
  await panel(page).getByRole("button", { name: "Revoke", exact: true }).click()
}

test.describe("Agents: an admin governs an agent's connector access (fixtures)", () => {
  test("a member is told admin access is required, and no grant is read or changed", async ({ page }) => {
    const errors = await open(page, {}, persona.smbMember)
    await expect(panel(page)).toContainText("Organization admin access is required to view or change tool grants.")
    await expect(panel(page).getByRole("button", { name: "Revoke" })).toHaveCount(0)
    expect(await calls(page, `GET ${LIST}`)).toBe(0)
    expect(errors).toEqual([])
  })

  test("a revoke with no answer isn't called unchanged: it says so and reads the grants back, once", async ({ page }) => {
    const errors = await open(page, { [REVOKE]: { status: 503, body: { detail: "Service unavailable" } } })
    const reads = await calls(page, `GET ${LIST}`)
    await revokeHubspot(page)
    await expect(page.getByText("We couldn’t confirm whether HubSpot access was revoked", { exact: true })).toBeVisible()
    await expect(page.getByText("Check the grants below before trying again.", { exact: true })).toBeVisible()
    await expect.poll(() => calls(page, `GET ${LIST}`), { message: "grants read back" }).toBeGreaterThan(reads)
    await page.waitForTimeout(400)
    expect(await calls(page, REVOKE), "one DELETE, never resent").toBe(1)
    expect(errors).toEqual([])
  })

  test("Core's refusal of a revoke shows its reason and says nothing changed", async ({ page }) => {
    const errors = await open(page, { [REVOKE]: { status: 403, body: { detail: "Admin required" } } })
    await revokeHubspot(page)
    await expect(page.getByText("Admin required. Nothing was changed.", { exact: true })).toBeVisible()
    expect(await calls(page, REVOKE)).toBe(1)
    expect(errors).toEqual([])
  })

  test("a grant with no answer says it couldn't confirm and reads the grants back before another grant", async ({ page }) => {
    const errors = await open(page, { [GRANT]: { status: 503, body: { detail: "Service unavailable" } } })
    const reads = await calls(page, `GET ${LIST}`)
    await panel(page).getByLabel("Connected system").selectOption("con_hubspot")
    await panel(page).getByLabel(/scopes/i).fill("deals.read")
    await panel(page).getByRole("button", { name: "Grant permission", exact: true }).click()
    await expect(page.getByText("We couldn't confirm whether access was granted. Check the grants below before granting again.", { exact: true })).toBeVisible()
    await expect.poll(() => calls(page, `GET ${LIST}`), { message: "grants read back" }).toBeGreaterThan(reads)
    expect(await calls(page, GRANT), "one PUT, never resent").toBe(1)
    expect(errors).toEqual([])
  })
})
