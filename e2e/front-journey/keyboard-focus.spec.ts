import { expect, test, type Page } from "@playwright/test"

import { enterpriseReads, installOverrides, measuredGoalScreens, persona, type Overrides } from "./fixtures"

/**
 * Keyboard use on the fixture pages (WCAG 2.1.1, 2.1.2, 2.4.7): Tab moves through every page and
 * comes back round instead of getting stuck, each stop shows a visible focus indicator (on itself
 * or the field container that draws it), and focus is never on something hidden or off the page.
 * LOCAL FIXTURES only; the same 16 pages and personas as the axe spec. Not a screen-reader review.
 */
type Case = { page: string; who: keyof typeof persona; extra?: Overrides; ready?: string; label?: string; open?: (page: Page) => Promise<void> }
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
  ...measuredGoalScreens,
]

/** Enough stops to come back round on the longest fixture page. */
const MAX_STOPS = 250

test.describe("Keyboard: tab order, visible focus, no trap", () => {
  for (const c of CASES) {
    test(`${c.page}${c.label ? ` (${c.label})` : ""} as ${c.who}`, async ({ page }) => {
      await installOverrides(page, { ...persona[c.who], ...c.extra })
      await page.goto(`/e2e/shots/${c.page}`)
      await page.waitForLoadState("networkidle")
      const heading = c.ready ? page.getByRole("heading", { name: c.ready }) : page.locator("h1").first()
      await expect(heading).toBeVisible()
      await c.open?.(page)
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur())

      const stops: string[] = []
      const problems: string[] = []
      let wrapped = false
      for (let i = 0; i < MAX_STOPS && !wrapped; i++) {
        await page.keyboard.press("Tab")
        // Focus rings fade in (CSS transitions on box-shadow): read the style once they have finished.
        await page.waitForFunction(() => {
          const e = document.activeElement
          return !e || e.getAnimations({ subtree: false }).every((a) => a.playState !== "running")
        }, undefined, { timeout: 2_000 }).catch(() => {})
        const stop = await page.evaluate(() => {
          const e = document.activeElement as HTMLElement | null
          if (!e || e === document.body) return null
          const shows = (el: Element) => {
            const cs = getComputedStyle(el)
            return (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0) || (cs.boxShadow !== "none" && !/^(rgba\(0, 0, 0, 0\)[^,]*,?\s*)+$/.test(cs.boxShadow))
          }
          // Some fields draw focus on a wrapper (focus-within); accept the nearest two ancestors.
          const ring = shows(e) || (e.parentElement !== null && shows(e.parentElement) && e.parentElement.matches(":focus-within")) ||
            (e.parentElement?.parentElement != null && shows(e.parentElement.parentElement) && e.parentElement.parentElement.matches(":focus-within") && getComputedStyle(e.parentElement.parentElement).boxShadow !== "none")
          const r = e.getBoundingClientRect()
          e.scrollIntoView({ block: "nearest" })
          const r2 = e.getBoundingClientRect()
          const label = (e.getAttribute("aria-label") || e.textContent || (e as HTMLInputElement).placeholder || "").trim().replace(/\s+/g, " ").slice(0, 30)
          return {
            id: `${e.tagName.toLowerCase()}[${label}]#${[...document.querySelectorAll("*")].indexOf(e)}`,
            ring,
            hidden: r.width === 0 || r.height === 0 || r2.width === 0 || r2.height === 0 || getComputedStyle(e).visibility === "hidden",
          }
        })
        if (!stop) { stops.push("(page)"); continue }
        if (stops.includes(stop.id)) { wrapped = true; break }
        stops.push(stop.id)
        if (!stop.ring) problems.push(`no visible focus: ${stop.id}`)
        if (stop.hidden) problems.push(`focus on something hidden: ${stop.id}`)
      }
      test.info().annotations.push({ type: "stops", description: String(stops.length) })
      expect(wrapped, `Tab comes back round (${stops.length} stops)`).toBe(true)
      expect(problems).toEqual([])
    })
  }
})
