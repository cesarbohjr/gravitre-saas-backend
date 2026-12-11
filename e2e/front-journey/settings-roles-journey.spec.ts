import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Enterprise admin journey: Settings > Roles on ISOLATED LOCAL FIXTURES, keyboard only. Who sees what
 * (a non-admin gets the "Admins only" lock and no editor), a failed load that recovers on Try again, and
 * editing a role permission: focus moves into the editor, stays on Save while the request is out and after
 * Core refuses or doesn't answer (one PUT, never resent), and returns to Edit roles when the editor closes.
 * Core enforces every permission; this proves what the page shows and sends. Not a screen-reader review.
 */
const PAGE = "/e2e/shots/settings-roles"
const PUT = "PUT /api/org/role-permissions"

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, overrides)
  await page.goto(PAGE)
  return errors
}

const focusIsCheckbox = (page: Page) =>
  page.evaluate(() => {
    const el = document.activeElement as HTMLButtonElement | null
    return !!el && el.getAttribute("role") === "checkbox" && !el.disabled
  })

/** Tab until the focused element matches; fails instead of looping forever. */
async function tabUntil(page: Page, done: () => Promise<boolean>, what: string, max = 120) {
  for (let i = 0; i < max; i++) {
    if (await done()) return
    await page.keyboard.press("Tab")
  }
  throw new Error(`Tab never reached ${what}`)
}
const isFocused = (page: Page, name: string) => () => page.getByRole("button", { name, exact: true }).evaluate((el) => el === document.activeElement).catch(() => false)

/** Open the editor from the keyboard and change one permission, ready to save. */
async function editOnePermission(page: Page) {
  const edit = page.getByRole("button", { name: "Edit roles" })
  await expect(edit).toBeVisible()
  await tabUntil(page, isFocused(page, "Edit roles"), "Edit roles")
  await page.keyboard.press("Enter")
  const editor = page.getByRole("region", { name: "Edit roles" })
  await expect(editor).toBeFocused()
  await tabUntil(page, () => focusIsCheckbox(page), "an editable permission")
  const box = page.locator(":focus")
  const before = await box.getAttribute("aria-checked")
  await page.keyboard.press("Space")
  await expect(box).toHaveAttribute("aria-checked", before === "true" ? "false" : "true")
  await expect(page.getByRole("region", { name: "Save role changes" })).toContainText("Unsaved changes.")
  await tabUntil(page, isFocused(page, "Save changes"), "Save changes")
}

test.describe("Enterprise admin: Settings > Roles with the keyboard (fixtures)", () => {
  test.skip(({ isMobile }) => isMobile, "Hardware-keyboard journey; the phone layout has its own touch checks.")

  test("a member gets the Admins only lock: no editor, no permission table, nothing sent", async ({ page }) => {
    const errors = await open(page, persona.smbMember)
    await expect(page.getByText("Admins only", { exact: true })).toBeVisible()
    await expect(page.getByRole("button", { name: "Edit roles" })).toHaveCount(0)
    await expect(page.getByRole("region", { name: "Role permissions table" })).toHaveCount(0)
    expect(await calls(page, PUT)).toBe(0)
    expect(errors).toEqual([])
  })

  test("a failed load says so and recovers on Try again, from the keyboard", async ({ page }) => {
    const errors = await open(page, { ...persona.enterpriseAdmin, "/api/org/role-permissions": { status: 500, body: { detail: "Unavailable" } } })
    await expect(page.getByText("Role permissions could not be loaded.").first()).toBeVisible()
    await expect(page.getByRole("button", { name: "Edit roles" })).toHaveCount(0)
    // The next read succeeds (the default synthetic matrix).
    await page.evaluate(() => {
      const w = window as unknown as { __FJ: Record<string, unknown> }
      delete w.__FJ["/api/org/role-permissions"]
    })
    await tabUntil(page, isFocused(page, "Try again"), "Try again")
    await page.keyboard.press("Enter")
    await expect(page.getByRole("region", { name: "Role permissions table" })).toBeVisible()
    await expect(page.getByRole("button", { name: "Edit roles" })).toBeVisible()
    expect(await calls(page, PUT)).toBe(0)
    expect(errors).toEqual([])
  })

  test("Edit roles moves focus into the editor, and Discard hands it back with nothing sent", async ({ page }) => {
    const errors = await open(page, persona.enterpriseAdmin)
    await editOnePermission(page)
    // Discard sits just before Save (Shift+Tab; Firefox's forward Tab cycle leaves the page for the browser UI).
    await page.keyboard.press("Shift+Tab")
    await expect(page.getByRole("button", { name: "Discard", exact: true })).toBeFocused()
    await page.keyboard.press("Enter")
    await expect(page.getByRole("region", { name: "Edit roles" })).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Edit roles" })).toBeFocused()
    expect(await calls(page, PUT)).toBe(0)
    expect(errors).toEqual([])
  })

  test("a refused save keeps focus on Save, shows Core's reason, keeps the change, and sends once", async ({ page }) => {
    const errors = await open(page, { ...persona.enterpriseAdmin, [PUT]: { status: 403, body: { detail: "Only owners can change roles." }, delayMs: 800 } })
    await editOnePermission(page)
    const save = page.getByRole("button", { name: /^(Save changes|Saving)$/ })
    await page.keyboard.press("Enter")
    await expect(save).toHaveAttribute("aria-disabled", "true")
    await expect(save).toBeFocused()
    await page.keyboard.press("Enter")
    await page.keyboard.press(" ")
    const reason = page.getByRole("region", { name: "Save role changes" }).getByRole("alert")
    await expect(reason).toHaveText("Only owners can change roles. Nothing was changed.")
    await expect(save).not.toHaveAttribute("aria-disabled", "true")
    await expect(save).toBeFocused()
    await expect(page.getByRole("region", { name: "Edit roles" })).toBeVisible()
    expect(await calls(page, PUT), "one PUT, never resent").toBe(1)
    expect(errors).toEqual([])
  })

  test("a save with no answer keeps focus, says it couldn't confirm, and isn't resent", async ({ page }) => {
    const errors = await open(page, { ...persona.enterpriseAdmin, [PUT]: { status: 503, body: { detail: "Service unavailable" } } })
    await editOnePermission(page)
    await page.keyboard.press("Enter")
    const reason = page.getByRole("region", { name: "Save role changes" }).getByRole("alert")
    await expect(reason).toContainText("We couldn't confirm whether this was saved.")
    await expect(page.getByRole("button", { name: "Save changes" })).toBeFocused()
    await page.waitForTimeout(500)
    expect(await calls(page, PUT), "one PUT, never resent").toBe(1)
    expect(errors).toEqual([])
  })

  test("a confirmed save closes the editor and hands focus back to Edit roles", async ({ page }) => {
    const errors = await open(page, persona.enterpriseAdmin)
    await editOnePermission(page)
    await page.keyboard.press("Enter")
    await expect(page.getByRole("region", { name: "Save role changes" })).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Edit roles" })).toBeFocused()
    expect(await calls(page, PUT)).toBe(1)
    expect(errors).toEqual([])
  })
})
