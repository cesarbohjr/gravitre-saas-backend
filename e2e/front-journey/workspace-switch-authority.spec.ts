import { expect, test, type Page } from "@playwright/test"
import {
  calls,
  enterpriseReads,
  installOverrides,
  me,
  MSP_ORG,
  ORG,
  persona,
  scopes,
  selectWorkspaceInThisTab,
  setReplies,
  suggestion,
  type Overrides,
} from "./fixtures"

/**
 * Admin controls follow the SELECTED workspace across switches, on ISOLATED LOCAL FIXTURES.
 * "Stale" answers are simulated by an auth/me reply for the previous org (or one that arrives late):
 * Core is not running here, and Core still authorizes every write. This proves the Front grants no
 * control from an answer that does not match the selected workspace, and keeps read access.
 */
const PAGE = "/e2e/shots/settings-enterprise?section=command-center"
const MSP = { id: MSP_ORG, name: "Harbor MSP" }

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, overrides)
  await page.goto(PAGE)
  return errors
}

const admin: Overrides = { ...persona.enterpriseAdmin, ...enterpriseReads }
/** Admin in the MSP org, member in Northwind; with both listed the app selects the MSP org. */
const NORTHWIND = { id: ORG, name: "Northwind Logistics" }
const adminInMsp: Overrides = {
  ...enterpriseReads,
  "/api/settings/lite-membership": { body: { is_admin: true } },
  "/api/auth/me": {
    body: me("admin", { orgId: MSP_ORG, organizations: [{ id: MSP_ORG, role: "admin" }, { id: ORG, role: "member" }] }),
  },
  "/api/organizations": {
    body: {
      organizations: [
        { id: MSP_ORG, name: MSP.name, role: "admin" },
        { id: ORG, name: NORTHWIND.name, role: "member" },
      ],
    },
  },
}

/** Switch environment through the app's own top-bar control. */
async function switchEnvironment(page: Page, to: "Staging" | "Production") {
  await page.getByRole("button", { name: /^Environment: .*Switch environment$/ }).click()
  await page.getByRole("menuitem", { name: new RegExp(to) }).click()
}
const scan = (page: Page) => page.getByRole("button", { name: "Scan audit data" })
const snapshot = (page: Page) => page.getByRole("button", { name: "Record snapshot" })
const recs = (page: Page) => page.locator("section", { has: page.getByRole("heading", { name: "Recommendations" }) })

async function expectReadOnly(page: Page) {
  await expect(scan(page)).toHaveCount(0)
  await expect(snapshot(page)).toHaveCount(0)
  await expect(recs(page).getByRole("button", { name: "Dismiss" })).toHaveCount(0)
  // Reading stays open: the recommendation and its Apply action are still there.
  await expect(recs(page).getByText(suggestion.title, { exact: false })).toBeVisible()
  await expect(recs(page).getByRole("button", { name: "Apply" })).toBeVisible()
}

test.describe("Admin controls follow the selected workspace (fixtures)", () => {
  test("same tab: a late answer for the previous workspace grants nothing in the new one", async ({ page }) => {
    const errors = await open(page, admin)
    await expect(scan(page)).toBeVisible()
    // The next auth/me answer is for the OLD org (stale scope) and arrives 2.5 s late.
    await setReplies(page, { "/api/auth/me": { body: me("owner"), delayMs: 2500 } })
    await selectWorkspaceInThisTab(page, MSP)
    await expectReadOnly(page)
    await page.waitForTimeout(3500) // let the late answer land
    await expectReadOnly(page)
    const sent = await scopes(page, "GET /api/auth/me")
    expect(sent.at(-1)?.org, "the role was asked for the newly selected org").toBe(MSP_ORG)
    expect(await calls(page, "POST /api/enterprise/integration-suggestions/scan")).toBe(0)
    expect(errors).toEqual([])
  })

  test("same tab: controls return only when Core answers admin for the newly selected workspace", async ({ page }) => {
    const errors = await open(page, admin)
    await expect(scan(page)).toBeVisible()
    await setReplies(page, {
      "/api/auth/me": { body: me("admin", { orgId: MSP_ORG, organizations: [{ id: MSP_ORG, role: "admin" }] }), delayMs: 1500 },
    })
    await selectWorkspaceInThisTab(page, MSP)
    // While that answer is in flight nothing is granted.
    await expect(scan(page)).toHaveCount(0)
    await expect(scan(page)).toBeVisible()
    expect((await scopes(page, "GET /api/auth/me")).at(-1)?.org).toBe(MSP_ORG)
    expect(errors).toEqual([])
  })

  test("another tab: switching the workspace there removes controls here", async ({ page, context }) => {
    const errors = await open(page, adminInMsp)
    // Granted because Core's answer names the org this tab selected (the MSP org).
    await expect(scan(page)).toBeVisible()
    // From here on, this tab's role answers are still the MSP-org answer (stale for any other org).
    const other = await context.newPage()
    await other.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
    await installOverrides(other, adminInMsp)
    await other.goto(PAGE)
    await expect(scan(other)).toBeVisible()
    await selectWorkspaceInThisTab(other, NORTHWIND)
    // This tab only hears the storage event.
    await expectReadOnly(page)
    await expect.poll(async () => (await scopes(page, "GET /api/auth/me")).at(-1)?.org).toBe(ORG)
    await other.close()
    expect(errors).toEqual([])
  })

  test("environment switch: no control from the previous environment while the new answer is in flight", async ({ page }, info) => {
    test.skip(info.project.name === "mobile-chromium", "the environment control is in the desktop top bar")
    const errors = await open(page, admin)
    await expect(scan(page)).toBeVisible()
    await setReplies(page, { "/api/auth/me": { body: me("admin"), delayMs: 1500 } })
    await switchEnvironment(page, "Staging")
    await expect(scan(page)).toHaveCount(0)
    await expect(scan(page)).toBeVisible()
    expect((await scopes(page, "GET /api/auth/me")).at(-1), "the role was asked for the new environment").toEqual({ org: ORG, env: "staging" })
    expect(errors).toEqual([])
  })

  test("environment switch: a member answer in the new environment removes the admin page, with a notice", async ({ page }, info) => {
    test.skip(info.project.name === "mobile-chromium", "the environment control is in the desktop top bar")
    const errors = await open(page, admin)
    await expect(scan(page)).toBeVisible()
    await setReplies(page, persona.smbMember)
    await switchEnvironment(page, "Staging")
    await expect(scan(page)).toHaveCount(0)
    await expect(snapshot(page)).toHaveCount(0)
    // This page is admin-only: a member gets the page's accessible notice, not a broken screen.
    await expect(page.getByText("Enterprise settings are only available to workspace owners and admins.", { exact: false })).toBeVisible()
    expect((await scopes(page, "GET /api/auth/me")).at(-1)).toEqual({ org: ORG, env: "staging" })
    expect(errors).toEqual([])
  })
})
