import { readFileSync } from "node:fs"
import { join } from "node:path"
import { expect, test } from "@playwright/test"
import { enterpriseReads, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Reviewed screenshot baselines on the isolated journey fixtures (no backend, no network).
 *
 * Reproducible by construction:
 * - viewport from the project: desktop 1280×800 or Pixel 7;
 * - light scheme, reduced motion, CSS animations and the caret off;
 * - the page clock fixed at FIXED_TIME, so relative times ("2 days ago") don't drift;
 * - Math.random replaced by a seeded generator (SEED), so anything random renders the same.
 *
 * Baselines live in e2e/front-journey/__screenshots__/<project>/. They are Linux renders from
 * `next start` on a completed `next build`: a dev-server render is not a baseline. To refresh them,
 * run with --update-snapshots against that build and review every changed image before committing.
 */
/**
 * The browser the baselines were reviewed on (BROWSER.json). Another build anti-aliases text
 * differently, so on 2026-12-10 Chrome for Testing 158 differed by 2–4% of pixels on all 16 pages
 * while 149 (build 1228) matched. That says nothing about the UI. So when the running browser
 * isn't the reviewed one, one check fails and says so, and the pixel comparisons are skipped:
 * the run stays red, without 16 failures that look like UI regressions.
 */
const REVIEWED = JSON.parse(readFileSync(join(__dirname, "__screenshots__", "BROWSER.json"), "utf8")) as Record<string, unknown>
const reviewedFor = (engine: string) => (typeof REVIEWED[engine] === "string" ? (REVIEWED[engine] as string) : null)
const BROWSER_MISMATCH = (engine: string, running: string, reviewed: string | null) =>
  reviewed
    ? `The baselines were reviewed on ${engine} ${reviewed}; this run uses ${running}. Run with the pinned browser (PLAYWRIGHT_BROWSERS_PATH holding chromium-${String(REVIEWED.chromiumBuild)}), or re-render and review the baselines and update BROWSER.json.`
    : `No baselines were reviewed on ${engine}; this run uses ${running}. Nothing can be compared until a reviewer approves ${engine} baselines.`

/** Candidate mode (FJ_CANDIDATES, see the config): render for review on any browser, compare nothing. */
const CANDIDATES = Boolean(process.env.FJ_CANDIDATES)

const FIXED_TIME = new Date("2026-12-09T12:00:00Z")
const SEED = 20261209

type Shot = { name: string; page: string; who: keyof typeof persona; extra?: Overrides; heading?: string }
const SHOTS: Shot[] = [
  { name: "home", page: "home", who: "smbOwner" },
  { name: "goal-detail", page: "goal-detail", who: "smbMember" },
  { name: "approvals", page: "approvals", who: "enterpriseAdmin" },
  { name: "play-detail", page: "play-detail/pipeline_recovery", who: "smbOwner" },
  { name: "run-detail", page: "run-detail", who: "smbMember" },
  { name: "assignment-detail", page: "assignment-detail", who: "mspOperatorInClient" },
  { name: "settings-enterprise", page: "settings-enterprise?section=command-center", who: "enterpriseAdmin", extra: enterpriseReads },
  { name: "billing-states", page: "billing-states", who: "smbOwner" },
]

test.describe("Reviewed screenshot baselines (fixtures)", () => {
  test("runs on the browser the baselines were reviewed on", async ({ browser, browserName }) => {
    test.skip(CANDIDATES, "Candidate run: images are written for review, not compared")
    const running = browser.version()
    const reviewed = reviewedFor(browserName)
    expect(running, BROWSER_MISMATCH(browserName, running, reviewed)).toBe(reviewed)
  })

  for (const s of SHOTS) {
    test(s.name, async ({ page, browser, browserName }) => {
      const reviewed = reviewedFor(browserName)
      test.skip(!CANDIDATES && browser.version() !== reviewed, BROWSER_MISMATCH(browserName, browser.version(), reviewed))
      await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" })
      await page.clock.install({ time: FIXED_TIME })
      await page.addInitScript((seed: number) => {
        let a = seed >>> 0
        Math.random = () => {
          a = (a + 0x6d2b79f5) >>> 0
          let t = a
          t = Math.imul(t ^ (t >>> 15), t | 1)
          t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
          return ((t ^ (t >>> 14)) >>> 0) / 4294967296
        }
      }, SEED)
      await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
      await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
      await installOverrides(page, { ...persona[s.who], ...s.extra })
      await page.goto(`/e2e/shots/${s.page}`)
      await page.waitForLoadState("networkidle")
      await expect(page.locator("h1").first()).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      await expect(page).toHaveScreenshot(`${s.name}.png`, {
        animations: "disabled",
        caret: "hide",
        scale: "css",
        maxDiffPixelRatio: 0.002,
      })
    })
  }
})
