import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Enterprise admin journey: Settings > Audit trail on ISOLATED LOCAL FIXTURES, keyboard only. Who sees it (a
 * member gets the Admins only lock and can't export), and exporting: focus stays on the export button while the
 * file is being prepared and after; a second key press is not a second export; when Core refuses the export
 * (audit_export is a per-role permission an owner can take away from admins) the page shows Core's reason; any
 * other failure says it failed and can be tried again. Core enforces the permission; this proves what the page
 * shows and sends. Not a screen-reader review.
 */
const PAGE = "/e2e/shots/settings-audit"
const EXPORT = "GET /api/audit/export"
const DENIED = "Your role doesn't allow this (export the audit trail). Ask an admin to change it in Trust & Safety > Role permissions."

async function open(page: Page, overrides: Overrides, who: Overrides = persona.enterpriseAdmin) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, { ...who, ...overrides })
  await page.goto(PAGE)
  return errors
}

/** Focus the CSV export button by keyboard (Tab, not a click). */
async function focusCsv(page: Page) {
  const csv = page.getByRole("button", { name: "CSV", exact: true })
  await expect(csv).toBeVisible()
  for (let i = 0; i < 150 && !(await csv.evaluate((el) => el === document.activeElement)); i++) await page.keyboard.press("Tab")
  await expect(csv).toBeFocused()
  return csv
}

test.describe("Enterprise admin: Settings > Audit trail with the keyboard (fixtures)", () => {
  test.skip(({ isMobile }) => isMobile, "Hardware-keyboard journey; the phone layout has its own touch checks.")

  test("a member gets the Admins only lock and nothing is exported", async ({ page }) => {
    const errors = await open(page, {}, persona.smbMember)
    await expect(page.getByText("Admins only", { exact: true })).toBeVisible()
    await expect(page.getByRole("button", { name: "CSV", exact: true })).toHaveCount(0)
    expect(await calls(page, EXPORT)).toBe(0)
    expect(errors).toEqual([])
  })

  test("exporting keeps focus on the button while preparing and after, and exports once", async ({ page }) => {
    const errors = await open(page, { [EXPORT]: { body: "id,action\n", delayMs: 800 } })
    const csv = await focusCsv(page)
    const download = page.waitForEvent("download")
    await page.keyboard.press("Enter")
    await expect(csv).toHaveAttribute("aria-disabled", "true")
    await expect(csv).toBeFocused()
    await page.keyboard.press("Enter")
    expect((await download).suggestedFilename()).toMatch(/^audit-export-.+\.csv$/)
    await expect(page.getByText("Exported CSV", { exact: true })).toBeVisible()
    await expect(csv).not.toHaveAttribute("aria-disabled", "true")
    await expect(csv).toBeFocused()
    expect(await calls(page, EXPORT), "a second key press while preparing is not a second export").toBe(1)
    expect(errors).toEqual([])
  })

  test("a refused export shows Core's reason and keeps focus", async ({ page }) => {
    const errors = await open(page, { [EXPORT]: { status: 403, body: { detail: DENIED } } })
    const csv = await focusCsv(page)
    await page.keyboard.press("Enter")
    await expect(page.getByText(DENIED, { exact: true })).toBeVisible()
    await expect(csv).toBeFocused()
    expect(await calls(page, EXPORT)).toBe(1)
    expect(errors).toEqual([])
  })

  test("an export that fails for another reason says so, keeps focus, and can be tried again", async ({ page }) => {
    const errors = await open(page, { [EXPORT]: { status: 500, body: { detail: "Internal Server Error" } } })
    const csv = await focusCsv(page)
    await page.keyboard.press("Enter")
    await expect(page.getByText("Couldn't export the audit trail. Try again.", { exact: true })).toBeVisible()
    await expect(csv).toBeFocused()
    expect(await calls(page, EXPORT)).toBe(1)
    expect(errors).toEqual([])
  })
})
