import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Enterprise admin journey: Settings > Security on ISOLATED LOCAL FIXTURES, keyboard only. Who can change
 * the controls (a member sees no editable switch and sends nothing), and changing them: focus stays on the
 * switch or select while the save is out (one PATCH, a second key press is not a second save), a refusal
 * from Core says nothing changed, a save with no answer says it couldn't confirm and reads the controls back
 * instead of resending, and a bad IP range is marked on the field itself. Core enforces every control;
 * this proves what the page shows and sends. Not a screen-reader review.
 */
const PAGE = "/e2e/shots/settings-security"
const KEY = "/api/settings/security"
const PATCH = `PATCH ${KEY}`
const CONTROLS = {
  requireTwoFactor: false,
  ipAllowlist: { enabled: true, ranges: ["10.0.0.0/24"] },
  sessionTimeout: "never",
  enforced: { requireTwoFactor: false, ipAllowlist: false, sessionTimeout: false },
}
const saved = (patch: Partial<typeof CONTROLS>) => ({ body: { security: { ...CONTROLS, ...patch } } })

async function open(page: Page, overrides: Overrides, who: Overrides = persona.enterpriseAdmin) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, { ...who, [KEY]: { body: { security: CONTROLS } }, ...overrides })
  await page.goto(PAGE)
  return errors
}

const twoFactor = (page: Page) => page.getByRole("switch", { name: "Require two factor authentication" })
const toast = (page: Page, text: string) => page.getByText(text, { exact: true })

/** Focus the 2FA switch from the keyboard (Tab, not a click) and turn it on with Space. */
async function toggleTwoFactor(page: Page) {
  const sw = twoFactor(page)
  await expect(sw).toBeEnabled()
  for (let i = 0; i < 120 && !(await sw.evaluate((el) => el === document.activeElement)); i++) await page.keyboard.press("Tab")
  await expect(sw).toBeFocused()
  await page.keyboard.press("Space")
  return sw
}

test.describe("Enterprise admin: Settings > Security with the keyboard (fixtures)", () => {
  test.skip(({ isMobile }) => isMobile, "Hardware-keyboard journey; the phone layout has its own touch checks.")

  test("a member can't change any control and nothing is sent", async ({ page }) => {
    const errors = await open(page, {}, persona.smbMember)
    await expect(page.getByRole("switch", { name: "Require two factor authentication", disabled: false })).toHaveCount(0)
    await expect(page.getByRole("textbox", { name: "Add IP range" })).toHaveCount(0)
    expect(await calls(page, PATCH)).toBe(0)
    expect(errors).toEqual([])
  })

  test("turning on two factor keeps focus on the switch while saving and after, and sends once", async ({ page }) => {
    const errors = await open(page, { [PATCH]: { ...saved({ requireTwoFactor: true }), delayMs: 800 } })
    const sw = await toggleTwoFactor(page)
    await expect(sw).toHaveAttribute("aria-disabled", "true")
    await expect(sw).toBeFocused()
    await page.keyboard.press("Space")
    await expect(sw).not.toHaveAttribute("aria-disabled", "true")
    await expect(sw).toHaveAttribute("aria-checked", "true")
    await expect(sw).toBeFocused()
    expect(await calls(page, PATCH), "a second key press during the save is not a second save").toBe(1)
    expect(errors).toEqual([])
  })

  test("a refused change says nothing changed, puts the switch back, and keeps focus", async ({ page }) => {
    const errors = await open(page, { [PATCH]: { status: 403, body: { detail: "Only owners can change security." } } })
    const sw = await toggleTwoFactor(page)
    await expect(toast(page, "Only owners can change security. Nothing was changed.")).toBeVisible()
    await expect(sw).toHaveAttribute("aria-checked", "false")
    await expect(sw).toBeFocused()
    expect(await calls(page, PATCH)).toBe(1)
    expect(errors).toEqual([])
  })

  test("a change with no answer says it couldn't confirm, reads the controls back, and isn't resent", async ({ page }) => {
    const errors = await open(page, { [PATCH]: { status: 503, body: { detail: "Service unavailable" } } })
    const reads = await calls(page, `GET ${KEY}`)
    const sw = await toggleTwoFactor(page)
    await expect(toast(page, "We couldn't confirm whether this was saved. Reload to see the current setting before trying again.")).toBeVisible()
    await expect.poll(() => calls(page, `GET ${KEY}`), { message: "the saved controls are read back" }).toBeGreaterThan(reads)
    await expect(sw).toBeFocused()
    await page.waitForTimeout(500)
    expect(await calls(page, PATCH), "one PATCH, never resent").toBe(1)
    expect(errors).toEqual([])
  })

  test("changing the session timeout from the keyboard keeps focus on the select", async ({ page }) => {
    const errors = await open(page, { [PATCH]: { ...saved({ sessionTimeout: "24h" }), delayMs: 600 } })
    const select = page.getByRole("combobox", { name: "Session timeout" })
    await select.focus()
    await select.selectOption("24h")
    await expect(select).toBeFocused()
    await expect(select).toHaveValue("24h")
    await page.waitForTimeout(900)
    await expect(select).toBeFocused()
    expect(await calls(page, PATCH)).toBe(1)
    expect(errors).toEqual([])
  })

  test("a bad IP range is marked on the field, announced, and not sent", async ({ page }) => {
    const errors = await open(page, {})
    const input = page.getByRole("textbox", { name: "Add IP range" })
    await input.focus()
    await page.keyboard.type("10.0.0.300/99")
    await page.keyboard.press("Enter")
    await expect(input).toHaveAttribute("aria-invalid", "true")
    const hint = page.getByRole("alert").filter({ hasText: "10.0.0.300/99 is not a valid IP address or CIDR range." })
    await expect(hint).toBeVisible()
    await expect(input).toHaveAttribute("aria-describedby", (await hint.getAttribute("id")) ?? "missing")
    await expect(input).toBeFocused()
    await page.keyboard.type("1")
    await expect(input).not.toHaveAttribute("aria-invalid", "true")
    expect(await calls(page, PATCH)).toBe(0)
    expect(errors).toEqual([])
  })
})
