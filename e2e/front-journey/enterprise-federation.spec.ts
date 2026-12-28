import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, me, ORG, persona, selectWorkspaceInThisTab, setReplies, type Overrides } from "./fixtures"

/**
 * Settings > Federation (enterprise partner organizations), route-specific, on ISOLATED LOCAL FIXTURES.
 * Shapes follow types/api.ts FederationPartnership and the /api/federation list routes. Core decides
 * consent; this proves the page shows a pending invite as pending, offers consent only to admins,
 * shows a refusal without retrying, and never announces an answer for a workspace that is no longer selected.
 */
const PAGE = "/e2e/shots/settings-federation"
const PARTNER = "00000000-0000-0000-0000-0000000000f1"
const OTHER = { id: "00000000-0000-0000-0000-0000000000f2", name: "Contoso" }
const invite = {
  id: "fp-1", orgAId: PARTNER, orgBId: ORG, currentOrgId: ORG, partnerOrgId: PARTNER, invitedByOrgId: PARTNER,
  status: "pending_partner", initiatorConsentAt: "2026-12-01T00:00:00Z", partnerConsentAt: null,
  createdAt: "2026-12-01T00:00:00Z", updatedAt: "2026-12-01T00:00:00Z", partnerOrgName: "Fabrikam Health",
}
const lists: Overrides = {
  "/api/federation/partnerships": { body: { partnerships: [invite] } },
  "/api/federation/handoffs": { body: { handoffs: [] } },
  "/api/federation/connector-grants": { body: { grants: [] } },
  "/api/federation/delegated-tasks": { body: { tasks: [] } },
  "/api/organizations": { body: { organizations: [{ id: ORG, name: "Northwind Logistics", role: "admin" }] } },
}
// Contoso joins the membership list only at the switch: listed at load, the app's own bootstrap
// prefers it over the harness org (the demo-org id), and the "switch" would change nothing.
const withOther = { body: { organizations: [{ id: ORG, name: "Northwind Logistics", role: "admin" }, { id: OTHER.id, name: OTHER.name, role: "admin" }] } }
// Toasts close on their own, so a check at the end can miss one: record whether the text ever appears.
const watchFor = (page: Page, text: string) => page.evaluate((t) => {
  const w = window as unknown as { __seen?: boolean }
  w.__seen = document.body.innerText.includes(t)
  new MutationObserver(() => { if (document.body.innerText.includes(t)) w.__seen = true })
    .observe(document.body, { childList: true, subtree: true, characterData: true })
}, text)
const everSeen = (page: Page) => page.evaluate(() => (window as unknown as { __seen?: boolean }).__seen === true)
const selectedOrg = (page: Page) => page.evaluate(() => JSON.parse(localStorage.getItem("gravitre:selectedOrg") ?? "null")?.id ?? null)
async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, { ...lists, ...overrides })
  await page.goto(PAGE)
  return errors
}
const partners = (page: Page) => page.getByRole("region", { name: "Partner organizations" })
const accept = (page: Page) => partners(page).getByRole("button", { name: "Accept" })

test.describe("Enterprise federation follows Core's consent and the selected workspace (fixtures)", () => {
  test("a member sees the invite as pending, with no consent or invite controls", async ({ page }) => {
    const errors = await open(page, persona.smbMember)
    await expect(partners(page).getByText("Fabrikam Health", { exact: true })).toBeVisible()
    await expect(partners(page).getByText("Pending consent")).toBeVisible()
    await expect(page.getByText("Admin access required to invite partners")).toBeVisible()
    await expect(accept(page)).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Invite partner" })).toHaveCount(0)
    expect(errors).toEqual([])
  })

  test("an admin's refused consent shows Core's reason, stays pending, and isn't retried", async ({ page }) => {
    const errors = await open(page, {
      ...persona.enterpriseAdmin,
      "POST /api/federation/partnerships/fp-1/accept": { status: 403, body: { detail: "Only org admins can accept partnerships." } },
    })
    await expect(page.getByText("1 partner invitation needs your consent.", { exact: false })).toBeVisible()
    await accept(page).click()
    await expect(page.getByText("Only org admins can accept partnerships.", { exact: false })).toBeVisible()
    await expect(partners(page).getByText("Pending consent")).toBeVisible()
    await expect(page.getByText("Partnership activated")).toHaveCount(0)
    await page.waitForTimeout(500)
    expect(await calls(page, "POST /api/federation/partnerships/fp-1/accept")).toBe(1)
    expect(errors).toEqual([])
  })

  test("an accept answered after a workspace switch is not announced or shown in the new workspace", async ({ page }) => {
    const errors = await open(page, {
      ...persona.enterpriseAdmin,
      "POST /api/federation/partnerships/fp-1/accept": { body: { partnership: { ...invite, status: "active" } }, delayMs: 1500 },
    })
    await expect(accept(page)).toBeVisible()
    expect(await selectedOrg(page)).toBe(ORG)
    await watchFor(page, "Partnership activated")
    await accept(page).click()
    await setReplies(page, { "/api/organizations": withOther, "/api/auth/me": { body: me("admin", { orgId: OTHER.id, organizations: [{ id: OTHER.id, role: "admin" }] }) }, "/api/federation/partnerships": { body: { partnerships: [] } } })
    await selectWorkspaceInThisTab(page, OTHER)
    expect(await selectedOrg(page)).toBe(OTHER.id)
    await expect(page.getByText("No partner organizations yet")).toBeVisible()
    await page.waitForTimeout(2000)
    expect(await calls(page, "POST /api/federation/partnerships/fp-1/accept")).toBe(1)
    expect(await everSeen(page)).toBe(false)
    await expect(page.getByText("Partnership activated")).toHaveCount(0)
    await expect(page.getByText("Fabrikam Health")).toHaveCount(0)
    expect(errors).toEqual([])
  })
})
