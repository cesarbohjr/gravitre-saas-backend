import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Nexus journey: Knowledge › Memory review on ISOLATED LOCAL FIXTURES. An admin decides whether a memory
 * is shared with every agent in the organization. A decision that gets no answer may still have been
 * carried out, so the page must not offer it again: it says it couldn't confirm, reads the queue back
 * and holds the decision buttons (keyboard focus stays on them). Core's refusal shows its reason and says
 * nothing was changed, and the decision stays available.
 */
const PAGE = "/e2e/shots/intelligence-memory?view=memory"
const MEMORY = "Refrigerated freight only ships"
const LIST = "GET /api/admin/memory-promotion/candidates"
const APPROVE = "POST /api/admin/memory-promotion/candidates/mpc_cold_chain/approve"
const REJECT = "POST /api/admin/memory-promotion/candidates/mpc_cold_chain/reject"

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, { ...persona.enterpriseAdmin, ...overrides })
  await page.goto(PAGE)
  await expect(page.getByText(MEMORY).first()).toBeVisible()
  await page.getByText(MEMORY).first().click()
  await expect(page.locator("blockquote").filter({ hasText: MEMORY })).toBeVisible()
  return errors
}

const button = (page: Page, cta: "approve" | "reject") => page.locator(`[data-review-cta="${cta}"]`)
const heldNote = (page: Page) => page.locator("[data-memory-decision-held]")

test.describe("Nexus: an admin reviews a memory for the organization (fixtures)", () => {
  test("an approval with no answer is held, read back and not sent again (keyboard)", async ({ page }) => {
    const errors = await open(page, { [APPROVE]: { status: 503, body: { detail: "Service unavailable" } } })
    const reads = await calls(page, LIST)
    await button(page, "approve").focus()
    await page.keyboard.press("Enter")
    await expect(heldNote(page)).toHaveText(
      /We couldn.t confirm whether this memory was approved for your organization\. Reload the page/,
    )
    await expect(heldNote(page)).toHaveAttribute("role", "status")
    await expect.poll(() => calls(page, LIST), { message: "review queue read back" }).toBeGreaterThan(reads)
    await expect(button(page, "approve")).toHaveAttribute("aria-disabled", "true")
    await expect(button(page, "reject")).toHaveAttribute("aria-disabled", "true")
    await expect(button(page, "approve")).toBeFocused()
    await page.keyboard.press("Enter")
    await button(page, "reject").click({ force: true })
    expect(await calls(page, APPROVE)).toBe(1)
    expect(await calls(page, REJECT)).toBe(0)
    await expect(page.getByText(/^Service unavailable$/)).toHaveCount(0)
    expect(errors).toEqual([])
  })

  test("a rejection with no answer says it couldn't be confirmed and holds the decision", async ({ page }) => {
    const errors = await open(page, { [REJECT]: { status: 502, body: { detail: "Bad gateway" } } })
    await button(page, "reject").click()
    await expect(heldNote(page)).toHaveText(/We couldn.t confirm whether this memory was rejected\./)
    await expect(button(page, "approve")).toHaveAttribute("aria-disabled", "true")
    await button(page, "approve").click({ force: true })
    expect(await calls(page, REJECT)).toBe(1)
    expect(await calls(page, APPROVE)).toBe(0)
    expect(errors).toEqual([])
  })

  test("Core's refusal shows its reason, says nothing was changed and keeps the decision available", async ({ page }) => {
    const errors = await open(page, { [APPROVE]: { status: 403, body: { detail: "Admin role required" } } })
    await button(page, "approve").click()
    await expect(page.getByText("Admin role required. Nothing was changed.").first()).toBeVisible()
    await expect(heldNote(page)).toHaveCount(0)
    await expect(button(page, "approve")).not.toHaveAttribute("aria-disabled", "true")
    await expect(button(page, "approve")).toBeEnabled()
    expect(await calls(page, APPROVE)).toBe(1)
    expect(errors).toEqual([])
  })
})
