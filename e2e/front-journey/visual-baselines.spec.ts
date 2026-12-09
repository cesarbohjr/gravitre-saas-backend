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
  for (const s of SHOTS) {
    test(s.name, async ({ page }) => {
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
