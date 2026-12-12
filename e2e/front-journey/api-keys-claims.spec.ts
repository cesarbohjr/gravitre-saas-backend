import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * API keys claim check on ISOLATED LOCAL FIXTURES. Core stores workspace API keys, but nothing in the API
 * authenticates with them yet (backend/app/routers/settings_api_keys.py). The capability map says Front must
 * not offer them as working. Every role must see that the API doesn't accept keys yet, and no copy may say a
 * key can already connect or call Gravitre.
 */
const PAGE = "/e2e/shots/settings?section=api-keys"
const LIST = "GET /api/settings/api-keys"
const CREATE = "POST /api/settings/api-keys"
const NOT_YET = /does not accept these keys for sign in yet/
const WORKING_CLAIMS = [
  /Keys let your own systems call Gravitre/,
  /Create a key above to connect/,
  /^Keys act as this workspace/m,
]

async function open(page: Page, who: Overrides, overrides: Overrides = {}) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, { ...who, [LIST]: { status: 200, body: { apiKeys: [] } }, ...overrides })
  await page.goto(PAGE)
  await expect(page.getByRole("heading", { name: "API keys" }).first()).toBeVisible()
  return errors
}

async function expectNoWorkingClaim(page: Page) {
  const text = await page.locator("body").innerText()
  for (const claim of WORKING_CLAIMS) expect(text, `copy claims keys work: ${claim}`).not.toMatch(claim)
}

test.describe("API keys: the page doesn't present keys as working (fixtures)", () => {
  test("a member is told the API doesn't accept keys yet, with no working claim", async ({ page }) => {
    const errors = await open(page, persona.smbMember)
    await expect(page.getByText(NOT_YET)).toBeVisible()
    await expect(page.getByText("Owner or admin permission is required to manage API keys.")).toBeVisible()
    await expectNoWorkingClaim(page)
    expect(await calls(page, LIST)).toBe(0)
    expect(errors).toEqual([])
  })

  test("an admin with no keys sees that keys don't sign in yet and no working claim", async ({ page }) => {
    const errors = await open(page, persona.enterpriseAdmin)
    await expect(page.getByText("No API keys yet")).toBeVisible()
    await expect(page.getByText(NOT_YET)).toBeVisible()
    await expect(page.getByText(/starts working when key sign in ships/)).toBeVisible()
    await expectNoWorkingClaim(page)
    expect(errors).toEqual([])
  })

  test("a newly created key says it won't sign in until key sign in ships", async ({ page }) => {
    const errors = await open(page, persona.enterpriseAdmin, {
      [CREATE]: {
        status: 200,
        body: { apiKey: { id: "key_fixture", name: "Warehouse sync", key: "gv_live_FIXTURE_NOT_A_SECRET", status: "active" } },
      },
    })
    await page.getByLabel("Key name").fill("Warehouse sync")
    await page.getByRole("button", { name: "Create key" }).click()
    const reveal = page.getByRole("status").filter({ hasText: "Copy your key now." })
    await expect(reveal).toContainText(/won.t sign in to the Gravitre API until key sign in ships/)
    expect(await calls(page, CREATE)).toBe(1)
    await expectNoWorkingClaim(page)
    expect(errors).toEqual([])
  })
})
