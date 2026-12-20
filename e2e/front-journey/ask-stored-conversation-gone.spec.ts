import { expect, test, type Page } from "@playwright/test"
import { ORG, calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Ask remembers the open conversation per workspace. When that conversation is not in the list,
 * Ask asks Core for it directly, and only Core's 403/404 clears it; an answer that isn't a refusal
 * (503) keeps it. Here the list itself can't be read. These cases pin the rendered behaviour: Core's
 * 404 lets the conversation go, a 503 keeps it, and the page reads that conversation a bounded number
 * of times rather than once per render. ISOLATED LOCAL FIXTURES.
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

/**
 * Startup reads, then no read loop. On load Ask reads the remembered conversation at most 3 times and
 * its messages at most 2 times (before the fix, an empty list rebuilt on every render made it 4-5 and
 * 3-4). After that, a new read of the conversation only follows a new read of the list (SWR retries
 * the failed list; Ask then checks the conversation once more), never one per render.
 */
async function expectReadsSettle(page: Page) {
  await page.waitForTimeout(3_000)
  const conv = () => calls(page, ONE)
  const list = () => calls(page, LIST)
  const startup = [await conv(), await calls(page, `${ONE}/messages`)]
  expect(startup[0], "conversation reads on load").toBeLessThanOrEqual(3)
  expect(startup[1], "messages reads on load").toBeLessThanOrEqual(2)
  const listBefore = await list()
  await page.waitForTimeout(8_000)
  expect(await conv() - startup[0], "conversation reads without a new list read").toBeLessThanOrEqual(await list() - listBefore)
  expect(await calls(page, `${ONE}/messages`)).toBe(startup[1])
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
