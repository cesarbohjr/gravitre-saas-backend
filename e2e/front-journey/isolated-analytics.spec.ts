import { expect, test } from "@playwright/test"

/**
 * Directive 7657079793. This harness's next dev runs the explicit E2E configuration (PLAYWRIGHT_E2E=1),
 * as Integration's disposable signed-in stack does. On the sign-in path (marketing layout) the browser
 * must not request marketing analytics. Every non-loopback request is still refused and recorded; nothing
 * is allowlisted. The ordinary-configuration side (GTM present) is __tests__/marketing/gtm-isolated-config.
 */
test("the disposable sign-in path loads no marketing analytics and makes no outside request", async ({ page }) => {
  const outside: string[] = []
  await page.context().route(
    (url) => !["localhost", "127.0.0.1"].includes(url.hostname) && !["data:", "blob:", "about:"].includes(url.protocol),
    (route) => { const u = new URL(route.request().url()); outside.push(`${route.request().resourceType()} ${u.origin}${u.pathname}`); return route.abort("blockedbyclient") },
  )
  await page.goto("/login?intent=login")
  await expect(page.getByRole("button", { name: /sign in|log in|continue/i }).first()).toBeVisible({ timeout: 60_000 })
  await page.waitForLoadState("networkidle")
  await expect(page.locator('script[src*="googletagmanager"], iframe[src*="googletagmanager"]')).toHaveCount(0)
  expect(await page.evaluate(() => document.documentElement.outerHTML.includes("GTM-P9TXQF82"))).toBe(false)
  expect(outside.filter((r) => r.includes("googletagmanager")), "analytics requested").toEqual([])
  expect(outside, "browser requests outside loopback").toEqual([])
})
