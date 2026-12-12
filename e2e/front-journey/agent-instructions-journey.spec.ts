import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Agents, training journey: Agents > Instructions on ISOLATED LOCAL FIXTURES. Core lets any workspace
 * member manage instructions (no admin rule on /api/training/instructions), so this proves what the page
 * shows and sends when a write is refused or gets no answer. A create with no answer must not invite a
 * second create: the page says it couldn't confirm, reads the list back and holds Save. Core's refusal
 * shows its reason and says nothing was created or changed.
 */
const PAGE = "/e2e/shots/training"
const LIST = "GET /api/training/instructions"
const CREATE = "POST /api/training/instructions"
const TOGGLE = "PATCH /api/training/instructions/ins_cite"
const REMOVE = "DELETE /api/training/instructions/ins_cite"

async function open(page: Page, overrides: Overrides, who: Overrides = persona.smbMember) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, { ...who, ...overrides })
  await page.goto(PAGE)
  await expect(page.getByText("Cite your sources").first()).toBeVisible()
  return errors
}

const saveButton = (page: Page) => page.getByRole("button", { name: /^(Save|Create|Add)\b.*(instruction|guardrail|guidance)|^Saving/i })

async function fillAndSave(page: Page) {
  await page.locator("#in-name").fill("Fixture rule")
  await page.locator("#in-text").fill("Always summarise in two sentences.")
  await saveButton(page).click()
}

test.describe("Agents: a member writes instructions (fixtures)", () => {
  test("a create with no answer says it couldn't be confirmed, reads the list back and holds Save", async ({ page }) => {
    const errors = await open(page, { [CREATE]: { status: 503, body: { detail: "Service unavailable" } } })
    const reads = await calls(page, LIST)
    await fillAndSave(page)
    const alert = page.getByRole("alert").filter({ hasText: /We couldn.t confirm whether this instruction was created\./ })
    await expect(alert).toBeVisible()
    await expect(alert).not.toContainText(/try again/i)
    await expect.poll(() => calls(page, LIST), { message: "instructions read back" }).toBeGreaterThan(reads)
    await expect(saveButton(page)).toHaveAttribute("aria-disabled", "true")
    await saveButton(page).click({ force: true })
    expect(await calls(page, CREATE)).toBe(1)
    expect(errors).toEqual([])
  })

  test("Core's refusal of a create shows its reason and says nothing was created", async ({ page }) => {
    const errors = await open(page, { [CREATE]: { status: 403, body: { detail: "Organization context required" } } })
    await fillAndSave(page)
    await expect(
      page.getByRole("alert").filter({ hasText: "Organization context required. Nothing was created." }),
    ).toBeVisible()
    expect(await calls(page, CREATE)).toBe(1)
    expect(errors).toEqual([])
  })

  test("switching an instruction with no answer says it couldn't be confirmed and reads the list back", async ({ page }) => {
    const errors = await open(page, { [TOGGLE]: { status: 503, body: { detail: "Service unavailable" } } })
    const reads = await calls(page, LIST)
    await page.getByRole("switch", { name: "Switch off Cite your sources" }).click()
    await expect(page.getByText(/We couldn.t confirm whether this was saved/).first()).toBeVisible()
    await expect.poll(() => calls(page, LIST), { message: "instructions read back" }).toBeGreaterThan(reads)
    expect(await calls(page, TOGGLE)).toBe(1)
    expect(errors).toEqual([])
  })

  test("Core's refusal of a delete shows its reason and says nothing changed", async ({ page }) => {
    const errors = await open(page, { [REMOVE]: { status: 404, body: { detail: "Instruction not found" } } })
    await page.getByRole("button", { name: "Delete Cite your sources" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: /^Delete/ }).click()
    await expect(page.getByText("Instruction not found. Nothing was changed.").first()).toBeVisible()
    expect(await calls(page, REMOVE)).toBe(1)
    expect(errors).toEqual([])
  })
})
