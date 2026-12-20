import { expect, test, type Page } from "@playwright/test"
import { ORG, calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Ask remembers the open conversation per workspace. When that conversation is not in the list,
 * Ask asks Core for it directly, and only Core's 403/404 clears it; an answer that isn't a refusal
 * (503) keeps it. Here the list itself can't be read, so every render rebuilds it. These cases pin
 * the rendered behaviour: Core's 404 lets the conversation go, a 503 keeps it, and the page's reads
 * of that conversation stop once it has loaded rather than repeating on each render.
 * ISOLATED LOCAL FIXTURES.
 *
 * Known and not fixed here: while the page starts, it reads the conversation and its messages
 * several times before settling (conversation 4-5, messages 3-4) (recorded in FRONT_MASTER_PLAN_STATUS.md).
 */
const PAGE = "/e2e/shots/ai"
const GONE = "11111111-2222-4333-8444-555555555555"
const STORED_KEY = `gravitre_ai_conversation_id:${ORG}:production`
const LIST = "GET /api/conversations"
const ONE = `GET /api/conversations/${GONE}`

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.addInitScript(
    ([key, id]) => {
      if (!sessionStorage.getItem("__fj_seeded")) {
        localStorage.setItem(key, id)
        sessionStorage.setItem("__fj_seeded", "1")
      }
    },
    [STORED_KEY, GONE] as const,
  )
  await installOverrides(page, { ...persona.smbMember, ...overrides })
  await page.goto(PAGE)
  await expect(page.getByRole("textbox", { name: "Message Gravitre" })).toBeVisible()
  return errors
}

const stored = (page: Page) => page.evaluate((key) => localStorage.getItem(key), STORED_KEY)

/** The reads of this conversation once the page has settled must not grow over a further 5 s. */
async function expectReadsSettle(page: Page) {
  await page.waitForTimeout(3_000)
  const before = [await calls(page, ONE), await calls(page, `${ONE}/messages`)]
  await page.waitForTimeout(5_000)
  expect([await calls(page, ONE), await calls(page, `${ONE}/messages`)]).toEqual(before)
  console.log(`settled reads: conversation ${before[0]}, messages ${before[1]}`)
}

test.describe("Ask: the remembered conversation is gone (fixtures)", () => {
  test("the list can't be read and Core says 404: Ask lets the conversation go", async ({ page }) => {
    const errors = await open(page, {
      [LIST]: { status: 503, body: { detail: "Service unavailable" } },
      [ONE]: { status: 404, body: { detail: "Conversation not found" }, delayMs: 1_500 },
      [`${ONE}/messages`]: { status: 404, body: { detail: "Conversation not found" } },
    })
    await expect.poll(() => calls(page, ONE), { timeout: 10_000 }).toBeGreaterThanOrEqual(1)
    await expect.poll(() => stored(page), { message: "Core's 404 clears the remembered conversation", timeout: 10_000 }).toBeNull()
    await expectReadsSettle(page)
    expect(await stored(page)).toBeNull()
    expect(errors).toEqual([])
  })

  test("the list can't be read and Core can't answer either: the conversation is kept", async ({ page }) => {
    const errors = await open(page, {
      [LIST]: { status: 503, body: { detail: "Service unavailable" } },
      [ONE]: { status: 503, body: { detail: "Service unavailable" }, delayMs: 1_500 },
      [`${ONE}/messages`]: { status: 503, body: { detail: "Service unavailable" } },
    })
    await expect.poll(() => calls(page, ONE), { timeout: 10_000 }).toBeGreaterThanOrEqual(1)
    await expectReadsSettle(page)
    expect(await stored(page)).toBe(GONE)
    expect(errors).toEqual([])
  })
})
