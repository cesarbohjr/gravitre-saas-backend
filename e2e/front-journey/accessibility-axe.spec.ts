import { existsSync, realpathSync } from "node:fs"
import { join } from "node:path"

import { expect, test, type Page } from "@playwright/test"

import { enterpriseReads, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Automated WCAG 2.2 A/AA checks (axe-core) on the fixture pages, per persona, desktop and phone.
 * LOCAL FIXTURES only. axe-core is the version eslint-plugin-jsx-a11y already pins in the lockfile
 * (through eslint-config-next), so no dependency is added. axe finds a subset of WCAG failures;
 * this is not a screen-reader or human accessibility review.
 */
/** apps/web → eslint-config-next → eslint-plugin-jsx-a11y → axe-core, through pnpm's real directories. Read lazily so a
 * missing package fails these tests only, not the whole suite's load. */
function axePath(): string {
  const sibling = (pkgDir: string, name: string) => realpathSync(join(realpathSync(pkgDir), "..", name))
  const next = join(__dirname, "..", "..", "apps", "web", "node_modules", "eslint-config-next")
  const file = join(sibling(sibling(next, "eslint-plugin-jsx-a11y"), "axe-core"), "axe.min.js")
  if (!existsSync(file)) throw new Error(`axe-core not found at ${file}`)
  return file
}

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]

/** `ready` names the page's main heading; the assistant opens as a window over the current page, so its heading is an h2. */
type Case = { page: string; who: keyof typeof persona; extra?: Overrides; ready?: string }
const CASES: Case[] = [
  { page: "home", who: "smbOwner" },
  { page: "goals", who: "smbOwner" },
  { page: "goal-detail", who: "smbMember" },
  { page: "plays", who: "smbOwner" },
  { page: "play-detail/pipeline_recovery", who: "smbOwner" },
  { page: "run-detail", who: "smbMember" },
  { page: "approvals", who: "enterpriseAdmin" },
  { page: "assignments", who: "mspOperatorInClient" },
  { page: "assignment-detail", who: "mspOperatorInClient" },
  { page: "ai", who: "smbMember", ready: "What do you want to get done?" },
  { page: "billing-states", who: "smbOwner" },
  { page: "connectors", who: "enterpriseAdmin" },
  { page: "settings-enterprise?section=command-center", who: "enterpriseAdmin", extra: enterpriseReads },
  { page: "settings-roles", who: "enterpriseAdmin" },
  { page: "settings-security", who: "enterpriseAdmin" },
  { page: "audit", who: "enterpriseAdmin" },
]

/** Colour contrast is measured on rendered pixels, so an entrance animation (`gv-rise` fades from opacity 0) caught
 * mid-fade blends text toward the background and reports a contrast the finished page doesn't have. Wait for every
 * finite running animation to finish first; the final colours are then what axe checks. */
async function settleAnimations(page: Page) {
  await page.evaluate(() =>
    Promise.all(
      document
        .getAnimations()
        .filter((a) => Number.isFinite(a.effect?.getComputedTiming().endTime ?? Infinity))
        .map((a) => a.finished.catch(() => undefined)),
    ),
  )
}

async function axe(page: Page) {
  await settleAnimations(page)
  await page.addScriptTag({ path: axePath() })
  return page.evaluate(async (tags) => {
    const w = window as unknown as { axe: { run: (ctx: Document, opts: unknown) => Promise<{ violations: Array<{ id: string; impact: string | null; help: string; nodes: Array<{ target: unknown[] }> }> }> } }
    const r = await w.axe.run(document, { runOnly: { type: "tag", values: tags }, resultTypes: ["violations"] })
    return r.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, targets: v.nodes.slice(0, 5).map((n) => n.target.join(" ")) }))
  }, TAGS)
}

test.describe("Accessibility (axe-core, WCAG 2.2 A/AA) on fixture pages", () => {
  for (const c of CASES) {
    test(`${c.page} as ${c.who}`, async ({ page }) => {
      await installOverrides(page, { ...persona[c.who], ...c.extra })
      await page.goto(`/e2e/shots/${c.page}`)
      await page.waitForLoadState("networkidle")
      const heading = c.ready ? page.getByRole("heading", { name: c.ready }) : page.locator("h1").first()
      await expect(heading).toBeVisible()
      const violations = await axe(page)
      const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical")
      test.info().annotations.push({ type: "axe", description: JSON.stringify(violations) })
      expect(serious, JSON.stringify(serious, null, 2)).toEqual([])
    })
  }
})
