import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Chat (assistant) journey on ISOLATED LOCAL FIXTURES: a signed-in member sends a message from the
 * keyboard and Gravitre refuses it (signed out, usage limit, assistant unavailable). The persistent status
 * line must carry Gravitre's reason, not "See the details below" with no details once the toast fades; the
 * Details panel must say the message wasn't answered rather than that a reply connection dropped; and
 * keyboard focus must come back to the composer. One send, never retried.
 */
const PAGE = "/e2e/shots/ai"
const SEND = "POST /api/chat"
const TEXT = "Summarise this week's open tickets"

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, { ...persona.smbMember, ...overrides })
  await page.goto(PAGE)
  await expect(composer(page)).toBeVisible()
  return errors
}

const composer = (page: Page) => page.getByRole("textbox", { name: "Message Gravitre" })
const statusLine = (page: Page) => page.locator("[data-gravitre-ai-runtime-state='failed']")

async function sendByKeyboard(page: Page) {
  await composer(page).click()
  await composer(page).fill(TEXT)
  await page.keyboard.press("Enter")
}

const CASES = [
  { name: "signed out", status: 401, detail: "Unauthorized", reason: "Please sign in again to continue" },
  { name: "usage limit", status: 402, detail: "Payment required", reason: "AI usage limit reached" },
  { name: "assistant unavailable", status: 503, detail: "Service unavailable", reason: "AI assistant is currently unavailable" },
] as const

test.describe("Chat: a member's message is refused (fixtures)", () => {
  for (const c of CASES) {
    test(`${c.name}: the status line keeps Gravitre's reason and focus returns to the composer`, async ({ page, isMobile }) => {
      const errors = await open(page, { [SEND]: { status: c.status, body: { detail: c.detail } } })
      await sendByKeyboard(page)
      await expect(statusLine(page)).toContainText(c.reason)
      await expect(statusLine(page)).not.toContainText("See the details below")
      if (!isMobile) await expect(composer(page)).toBeFocused()
      expect(await calls(page, SEND)).toBe(1)
      expect(errors).toEqual([])
    })
  }

  test("the Details panel says the message wasn't answered, not that a reply connection dropped", async ({ page }) => {
    const errors = await open(page, { [SEND]: { status: 402, body: { detail: "Payment required" } } })
    await sendByKeyboard(page)
    await statusLine(page).getByRole("button", { name: "Details" }).click()
    const panel = page.getByRole("dialog", { name: "Did not complete" })
    await expect(panel).toContainText(/Gravitre didn.t answer this message/)
    await expect(panel).toContainText("AI usage limit reached")
    await expect(panel).not.toContainText("reply connection ended")
    // The panel must be on top of the workspace, not opened underneath it. It slides in and a toast
    // may briefly cover a point, so wait for it to settle; before the fix it never became topmost.
    await expect
      .poll(
        () =>
          panel.evaluate((el) => {
            const r = el.getBoundingClientRect()
            const hit = document.elementFromPoint(r.left + r.width / 2, r.top + Math.min(r.height / 2, 160))
            return el.contains(hit)
          }),
        { message: "Details panel is the topmost layer", timeout: 5000 },
      )
      .toBe(true)
    expect(await calls(page, SEND)).toBe(1)
    expect(errors).toEqual([])
  })
})
