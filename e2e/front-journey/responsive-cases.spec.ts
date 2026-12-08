import { expect, test } from "@playwright/test"

/**
 * Exact local responsive cases (LOCAL FIXTURES, no backend). The customer-facing outcome pages at
 * fixed widths: the page renders its heading, nothing scrolls sideways, and no script error or
 * request to another host happens. Runs once, in the desktop project, at the widths below.
 * Responsive web is not native mobile: FRONT-007 stays postlaunch.
 */
const WIDTHS = [
  { name: "phone-375", width: 375, height: 812 },
  { name: "tablet-768", width: 768, height: 1024 },
  { name: "small-laptop-1024", width: 1024, height: 768 },
  { name: "laptop-1280", width: 1280, height: 800 },
  { name: "desktop-1440", width: 1440, height: 900 },
] as const

const PAGES = ["goals", "goal-detail", "approvals", "plays", "play-detail/pipeline_recovery", "run-detail", "ai", "outcome-states"] as const

test.describe("Responsive cases on fixture pages", () => {
  test.beforeEach(({}, info) => {
    test.skip(info.project.name !== "desktop-chromium", "viewport set per case; runs once")
  })

  // The dev server compiles a route on its first request, and that first client render can log
  // development-only warnings. Compile every page once before any case is measured, so each case
  // sees the page as it serves it, not the compiler's first pass.
  test.beforeAll(async ({ browser }, info) => {
    if (info.project.name !== "desktop-chromium") return
    test.setTimeout(240_000)
    const p = await browser.newPage()
    for (const page of PAGES) {
      await p.goto(`/e2e/shots/${page}`)
      await p.waitForLoadState("networkidle")
    }
    await p.close()
  })

  for (const size of WIDTHS) {
    for (const page of PAGES) {
      test(`${page} at ${size.name}`, async ({ page: p }) => {
        const errors: string[] = []
        const external = new Set<string>()
        p.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
        p.on("console", (m) => {
          if (m.type() === "error") errors.push(m.text())
        })
        await p.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => {
          external.add(new URL(route.request().url()).host)
          return route.abort("blockedbyclient")
        })
        // Vercel's analytics scripts are served by Vercel's edge, not by `next start`. Locally they
        // 404 and log errors that say nothing about the page, so answer them with an empty script
        // and record that it happened.
        await p.route("**/_vercel/**", (route) => {
          test.info().annotations.push({ type: "vercel-edge-stubbed", description: new URL(route.request().url()).pathname })
          return route.fulfill({ status: 200, contentType: "text/javascript", body: "" })
        })
        await p.setViewportSize({ width: size.width, height: size.height })
        const res = await p.goto(`/e2e/shots/${page}`)
        expect(res?.status()).toBe(200)
        await expect(p.locator("h1:visible, h2:visible").first()).toBeVisible()
        await p.waitForLoadState("networkidle")
        const { scrollWidth, innerWidth } = await p.evaluate(() => ({
          scrollWidth: document.documentElement.scrollWidth,
          innerWidth: window.innerWidth,
        }))
        expect(scrollWidth, "no sideways scrolling").toBeLessThanOrEqual(innerWidth)
        expect([...external], "no request leaves localhost").toEqual([])
        expect(errors, "no script errors").toEqual([])
      })
    }
  }
})
