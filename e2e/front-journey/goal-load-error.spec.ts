import { expect, test, type Page } from "@playwright/test"
import { installOverrides, persona, type Reply } from "./fixtures"

/**
 * Directive 7658146021: an ordinary not-found Goal gets a plain message with no database text. Core's refusal
 * stays (nothing about the Goal is shown, the status is kept for diagnostics). Local fixtures on the rendered
 * Goal page; not signed-in proof.
 */
const PROGRESS = "/api/goals/objectives/goal_overdue/progress"
const DB_TEXT = "Cannot coerce the result to a single JSON object"

async function open(page: Page, reply: Reply) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  await installOverrides(page, { ...persona.smbOwner, [PROGRESS]: reply })
  await page.goto("/e2e/shots/goal-detail")
  await expect(page.getByTestId("goal-load-error")).toBeVisible()
  return errors
}

test("not found: plain message, no database text, no retry, refusal kept", async ({ page }) => {
  const errors = await open(page, { status: 404, body: { detail: DB_TEXT } })
  const card = page.getByTestId("goal-load-error")
  await expect(card).toContainText("Goal not found")
  await expect(card).toContainText("This goal isn't in the workspace you're using.")
  await expect(card).toHaveAttribute("data-error-status", "404")
  expect(await page.locator("body").innerText()).not.toContain(DB_TEXT)
  await expect(card.getByRole("button", { name: /try again|retry/i })).toHaveCount(0)
  await expect(page.getByTestId("goal-announcer")).toHaveText("Could not load this goal.")
  await expect(page.locator("#ledger")).toHaveCount(0)
  expect(errors).toEqual([])
})

test("server failure: plain message and Try again", async ({ page }) => {
  const errors = await open(page, { status: 500, body: { detail: 'relation "objective_progress" does not exist' } })
  const card = page.getByTestId("goal-load-error")
  await expect(card).toContainText("Gravitre couldn't load this goal right now.")
  expect(await page.locator("body").innerText()).not.toContain("relation")
  await expect(card.getByRole("button", { name: /try again|retry/i })).toHaveCount(1)
  expect(errors).toEqual([])
})
