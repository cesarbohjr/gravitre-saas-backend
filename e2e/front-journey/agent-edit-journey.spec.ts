import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Agents, edit role journey: Agent detail > Capabilities on ISOLATED LOCAL FIXTURES. Core's PATCH
 * /api/agents/{id} uses require_admin, so a member sees the agent's capabilities read-only with a note
 * instead of controls that Core would refuse. An admin whose save gets no answer is told it couldn't be
 * confirmed and the agent is read back; Core's refusal shows its reason and says nothing changed. Core
 * enforces authorization; this proves what the page shows and sends.
 */
const PAGE = "/e2e/shots/agent-detail"
const SAVE = "PATCH /api/agents/agt_lead_triage"
const READ = "GET /api/agents/agt_lead_triage"

async function open(page: Page, overrides: Overrides, who: Overrides = persona.enterpriseAdmin) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, { ...who, ...overrides })
  await page.goto(PAGE)
  await page.getByRole("tab", { name: /^Capabilities/ }).click()
  return errors
}

const save = (page: Page) => page.getByRole("button", { name: /Save capabilities|Saving/ })

async function changeAndSave(page: Page) {
  await page.getByRole("button", { name: /^Analyze data/ }).click()
  await save(page).click()
}

test.describe("Agents: an admin edits an agent (fixtures)", () => {
  test("a member sees capabilities read-only, told only admins can change them, and saves nothing", async ({ page }) => {
    const errors = await open(page, {}, persona.smbMember)
    await expect(page.getByText("Only organization admins can change this agent.", { exact: true })).toBeVisible()
    await expect(page.getByRole("button", { name: /^Analyze data/ })).toBeDisabled()
    await expect(page.getByRole("button", { name: /Save capabilities/ })).toHaveCount(0)
    expect(await calls(page, SAVE)).toBe(0)
    expect(errors).toEqual([])
  })

  test("a save with no answer says it couldn't be confirmed and reads the agent back", async ({ page }) => {
    const errors = await open(page, { [SAVE]: { status: 503, body: { detail: "Service unavailable" } } })
    const reads = await calls(page, READ)
    await changeAndSave(page)
    await expect(page.getByRole("alert").filter({ hasText: "We couldn't confirm whether this was saved." })).toBeVisible()
    await expect.poll(() => calls(page, READ), { message: "agent read back" }).toBeGreaterThan(reads)
    expect(await calls(page, SAVE)).toBe(1)
    expect(errors).toEqual([])
  })

  test("Core's refusal shows its reason and says nothing changed", async ({ page }) => {
    const errors = await open(page, { [SAVE]: { status: 403, body: { detail: "Admin required" } } })
    await changeAndSave(page)
    await expect(page.getByRole("alert").filter({ hasText: "Admin required. Nothing was changed." })).toBeVisible()
    expect(await calls(page, SAVE)).toBe(1)
    expect(errors).toEqual([])
  })

  test("on a phone, Save scrolls clear of the bottom navigation", async ({ page, isMobile }) => {
    test.skip(!isMobile, "phone layout")
    await open(page, {})
    await page.getByRole("button", { name: /^Analyze data/ }).click()
    // Scroll the page all the way down, as far as a finger can.
    await page.locator("main").evaluate((el) => { el.scrollTop = el.scrollHeight })
    const button = await save(page).boundingBox()
    const nav = await page.locator("[data-mobile-bottom-nav]").boundingBox()
    expect(button && nav && button.y + button.height <= nav.y, "Save sits above the phone nav").toBe(true)
  })

  test("saving by keyboard keeps focus on Save while it works", async ({ page, isMobile }) => {
    test.skip(isMobile, "keyboard path")
    await open(page, { [SAVE]: { status: 503, body: { detail: "Service unavailable" }, delayMs: 600 } })
    await page.getByRole("button", { name: /^Analyze data/ }).click()
    await save(page).focus()
    await page.keyboard.press("Enter")
    await expect(save(page)).toHaveAttribute("aria-disabled", "true")
    await expect(save(page)).toBeFocused()
    await page.keyboard.press("Enter")
    await expect(page.getByRole("alert").filter({ hasText: "We couldn't confirm" })).toBeVisible()
    await expect(save(page)).toBeFocused()
    expect(await calls(page, SAVE)).toBe(1)
  })
})
