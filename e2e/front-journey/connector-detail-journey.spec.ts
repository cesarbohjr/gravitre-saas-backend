import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Connectors journey: one connector's page on ISOLATED LOCAL FIXTURES. Core gates connector writes with
 * require_capability("manage_connectors"), which members hold by default, so this proves what the page
 * shows and sends when a write is refused or gets no answer. A remove with no answer may have removed the
 * connector: the page must say it couldn't confirm, read the connector back and hold Remove instead of
 * saying "Could not remove". Core's refusal shows its reason and says nothing was removed or changed.
 */
const PAGE = "/e2e/shots/connector-detail/con_hubspot"
const READ = "GET /api/connectors/con_hubspot"
const REMOVE = "POST /api/connectors/con_hubspot/delete"
const SAVE = "PATCH /api/connectors/con_hubspot"

async function open(page: Page, overrides: Overrides, who: Overrides = persona.smbMember) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, { ...who, ...overrides })
  await page.goto(PAGE)
  await expect(page.getByRole("region", { name: "Remove connector" })).toBeVisible()
  return errors
}

const removeCardButton = (page: Page) => page.getByRole("region", { name: "Remove connector" }).getByRole("button", { name: /^Remove / })

async function confirmRemove(page: Page) {
  await removeCardButton(page).click()
  const dialog = page.getByRole("alertdialog")
  await dialog.getByLabel("Connector name").fill("HubSpot")
  await dialog.getByRole("button", { name: "Remove", exact: true }).click()
}

test.describe("Connectors: a member manages a connector (fixtures)", () => {
  test("a remove with no answer says it couldn't be confirmed, reads the connector back and holds Remove", async ({ page }) => {
    const errors = await open(page, { [REMOVE]: { status: 503, body: { detail: "Service unavailable" } } })
    const reads = await calls(page, READ)
    await confirmRemove(page)
    await expect(page.getByText(/We couldn.t confirm whether HubSpot was removed/).first()).toBeVisible()
    await expect(page.getByText(/Could not remove/)).toHaveCount(0)
    await expect.poll(() => calls(page, READ), { message: "connector read back" }).toBeGreaterThan(reads)
    await expect(removeCardButton(page)).toHaveAttribute("aria-disabled", "true")
    await removeCardButton(page).click({ force: true })
    await expect(page.getByRole("alertdialog")).toHaveCount(0)
    expect(await calls(page, REMOVE)).toBe(1)
    expect(errors).toEqual([])
  })

  test("Core's refusal of a remove shows its reason and says nothing was removed", async ({ page }) => {
    const errors = await open(page, { [REMOVE]: { status: 403, body: { detail: "Missing permission: manage_connectors" } } })
    await confirmRemove(page)
    await expect(page.getByText("Missing permission: manage_connectors. Nothing was removed.").first()).toBeVisible()
    expect(await calls(page, REMOVE)).toBe(1)
    expect(errors).toEqual([])
  })

  test("a sync interval change with no answer says it couldn't be confirmed and reads the connector back", async ({ page }) => {
    const errors = await open(page, { [SAVE]: { status: 503, body: { detail: "Service unavailable" } } })
    const reads = await calls(page, READ)
    await page.getByLabel("Sync interval").selectOption({ index: 0 })
    await expect(page.getByText(/We couldn.t confirm whether this was saved/).first()).toBeVisible()
    await expect.poll(() => calls(page, READ), { message: "connector read back" }).toBeGreaterThan(reads)
    expect(await calls(page, SAVE)).toBe(1)
    expect(errors).toEqual([])
  })

  test("Core's refusal of a sync interval change shows its reason and says nothing changed", async ({ page }) => {
    const errors = await open(page, { [SAVE]: { status: 403, body: { detail: "Missing permission: manage_connectors" } } })
    await page.getByLabel("Sync interval").selectOption({ index: 0 })
    await expect(page.getByText("Missing permission: manage_connectors. Nothing was changed.").first()).toBeVisible()
    expect(await calls(page, SAVE)).toBe(1)
    expect(errors).toEqual([])
  })
})
