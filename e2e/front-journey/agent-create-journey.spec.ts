import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Agents, create role journey: /agents/new on ISOLATED LOCAL FIXTURES. Core's create route uses
 * require_admin, so a member is told up front that only admins add team members instead of filling in
 * the whole wizard to be refused at the end. An admin whose create gets no answer is told it couldn't be
 * confirmed, the agent list is read back, and Create stays held (one POST, never resent); Core's refusal
 * shows its reason and says nothing was created. Core enforces authorization; this proves what the page
 * shows and sends.
 */
const PAGE = "/e2e/shots/agent-new"
const CREATE = "POST /api/agents"
const LIST = "GET /api/agents"

async function open(page: Page, overrides: Overrides, who: Overrides = persona.enterpriseAdmin) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, {
    ...who,
    "/api/agents": { body: { agents: [] } },
    // Admins choose a spoken voice on step 1; a one-voice fixture library.
    "/api/voice/library": { body: { voices: [{ voice_id: "voice-fixture-1", key: "fixture", name: "Fixture Voice" }] } },
    ...overrides,
  })
  await page.goto(PAGE)
  return errors
}

async function walkToCreate(page: Page) {
  await page.getByRole("textbox", { name: /^Name/ }).fill("Renewal Desk")
  await page.getByRole("textbox", { name: /^Purpose/ }).fill("Prepare renewal summaries for account managers")
  await page.getByRole("button", { name: /^Fixture Voice/ }).click()
  await page.getByRole("button", { name: "Continue" }).click()
  await page.getByRole("button", { name: /^Analyze data/ }).click()
  for (let step = 2; step < 5; step += 1) await page.getByRole("button", { name: "Continue" }).click()
  return page.getByRole("button", { name: /Create team member/ })
}

test.describe("Agents: an admin adds a team member (fixtures)", () => {
  test("a member is told only admins add team members, and no wizard or create is offered", async ({ page }) => {
    const errors = await open(page, {}, persona.smbMember)
    await expect(page.getByText("Only organization admins can add team members.", { exact: true })).toBeVisible()
    await expect(page.getByRole("textbox", { name: /^Name/ })).toHaveCount(0)
    await expect(page.getByRole("link", { name: "Back to your AI team" })).toHaveAttribute("href", "/agents")
    expect(await calls(page, CREATE)).toBe(0)
    expect(errors).toEqual([])
  })

  test("the wizard's name and purpose fields are labelled", async ({ page }) => {
    await open(page, {})
    await expect(page.getByRole("textbox", { name: /^Name/ })).toBeVisible()
    await expect(page.getByRole("textbox", { name: /^Purpose/ })).toBeVisible()
  })

  test("a create with no answer says it couldn't be confirmed, reads agents back and holds Create", async ({ page }) => {
    const errors = await open(page, { [CREATE]: { status: 503, body: { detail: "Service unavailable" } } })
    const create = await walkToCreate(page)
    const reads = await calls(page, LIST)
    await create.click()
    await expect(page.getByRole("alert").filter({ hasText: "We couldn’t confirm whether Renewal Desk was created." })).toBeVisible()
    await expect(page.getByRole("link", { name: "Check your AI team" })).toHaveAttribute("href", "/agents")
    await expect.poll(() => calls(page, LIST), { message: "agents read back" }).toBeGreaterThan(reads)
    await expect(create).toHaveAttribute("aria-disabled", "true")
    await create.click({ force: true })
    await page.waitForTimeout(400)
    expect(await calls(page, CREATE), "one POST, never resent").toBe(1)
    await expect(page).toHaveURL(new RegExp(`${PAGE}$`))
    expect(errors).toEqual([])
  })

  test("Core's refusal shows its reason and says nothing was created", async ({ page }) => {
    const errors = await open(page, { [CREATE]: { status: 400, body: { detail: "Agent limit reached for starter tier" } } })
    const create = await walkToCreate(page)
    await create.click()
    await expect(page.getByRole("alert").filter({ hasText: "Agent limit reached for starter tier. Nothing was created." })).toBeVisible()
    await expect(create).not.toHaveAttribute("aria-disabled", "true")
    expect(await calls(page, CREATE)).toBe(1)
    expect(errors).toEqual([])
  })

  test("creating by keyboard keeps focus on Create while it works", async ({ page, isMobile }) => {
    test.skip(isMobile, "keyboard path")
    await open(page, { [CREATE]: { status: 503, body: { detail: "Service unavailable" }, delayMs: 600 } })
    const create = await walkToCreate(page)
    await create.focus()
    await page.keyboard.press("Enter")
    await expect(create).toHaveAttribute("aria-disabled", "true")
    await expect(create).toBeFocused()
    await page.keyboard.press("Enter")
    await expect(page.getByRole("alert").filter({ hasText: "We couldn’t confirm" })).toBeVisible()
    await expect(create).toBeFocused()
    expect(await calls(page, CREATE)).toBe(1)
  })
})
