import { expect, test } from "@playwright/test"

import { enterpriseReads, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Reflow and text resize on the fixture pages (WCAG 1.4.10 and 1.4.4). At 320 CSS px wide (the
 * narrowest phone still in use, 1280 px at 400% zoom) and at doubled text size on a 375 px phone,
 * nothing may make the page scroll sideways. Tables and code blocks may scroll inside their own
 * box (1.4.10 allows two-dimensional content); the page itself may not. LOCAL FIXTURES only; the
 * same 16 pages and personas as the axe and keyboard specs. Runs once, in the desktop project.
 */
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

const SIZES = [
  { name: "320 px", width: 320, height: 640, text: 1 },
  { name: "200% text at 375 px", width: 375, height: 812, text: 2 },
] as const

test.describe("Reflow: no sideways scrolling at 320 px or doubled text", () => {
  test.beforeEach(({}, info) => {
    // The viewport is set per case, so the phone project would only repeat Chromium. Firefox and
    // WebKit run it too when they are enabled (FJ_ENGINES=all): text and layout differ per engine.
    test.skip(!["desktop-chromium", "desktop-firefox", "desktop-webkit"].includes(info.project.name), "viewport set per case; once per engine")
  })

  for (const size of SIZES) {
    for (const c of CASES) {
      test(`${c.page} as ${c.who}, ${size.name}`, async ({ page }) => {
        // Open finding, not fixed by Front: the Home hero art has a 260px minimum height with a
        // 520:340 ratio, which forces it to 397px wide and cuts it off on any phone narrower than
        // about 430px (both cases here, and the 412px Pixel 7 of the reviewed screenshot). Changing
        // it also changes the reviewed Pixel 7 screenshot of Home, which Front may not replace, so
        // it waits for a design review. This case is expected to fail until then, and turns red
        // (as an unexpected pass) the day it is fixed.
        test.fail(c.page === "home", "Home hero art wider than a phone screen (open, needs design review)")
        await installOverrides(page, { ...persona[c.who], ...c.extra })
        await page.setViewportSize({ width: size.width, height: size.height })
        await page.goto(`/e2e/shots/${c.page}`)
        await page.waitForLoadState("networkidle")
        const heading = c.ready ? page.getByRole("heading", { name: c.ready }) : page.locator("h1").first()
        await expect(heading).toBeVisible()
        // Text-only resize, as a browser's text-size setting does: the root font size doubles.
        if (size.text !== 1) await page.addStyleTag({ content: `html { font-size: ${size.text * 100}% !important; }` })
        await page.waitForTimeout(250)
        const overflow = await page.evaluate(() => {
          const vw = document.documentElement.clientWidth
          // Two-dimensional content may scroll inside its own box (1.4.10 exception).
          const TWO_D = "table, pre, code, [role=grid], [role=table], [role=treegrid]"
          const twoD = (el: Element) => el.closest(TWO_D) !== null || el.querySelector(TWO_D) !== null
          // A deliberate sideways strip (tabs, chips, cards) that sits inside the screen and scrolls
          // on its own: recorded for the design review, not failed here.
          const stripOf = (el: Element): HTMLElement | null => {
            for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
              const o = getComputedStyle(p).overflowX
              if ((o === "auto" || o === "scroll") && p.getBoundingClientRect().right <= vw + 1 && p !== document.querySelector("main")) return p
            }
            return null
          }
          const name = (el: HTMLElement) => {
            const label = (el.getAttribute("aria-label") || el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 40)
            const cls = typeof el.className === "string" && el.className ? "." + el.className.split(/\s+/).slice(0, 3).join(".") : ""
            return `${el.tagName.toLowerCase()}${cls} [${label}]`
          }
          const wide: string[] = []
          const boxes: string[] = []
          const strips = new Set<string>()
          for (const el of document.querySelectorAll<HTMLElement>("body *")) {
            const cs = getComputedStyle(el)
            if (cs.display === "none" || cs.visibility === "hidden") continue
            const r = el.getBoundingClientRect()
            // A box that scrolls or clips sideways around ordinary content hides the overflow, it doesn't reflow.
            if (r.width === 0 || r.height === 0 || r.right <= vw + 1) continue
            if (el.closest(TWO_D)) continue
            // Shapes inside an SVG are clipped by the SVG's own box, which is checked itself.
            if (el instanceof SVGElement && el.tagName.toLowerCase() !== "svg") continue
            // Decorative art hidden from assistive technology.
            if (el.closest('[aria-hidden="true"]')) continue
            const strip = stripOf(el)
            if (strip) { if (!twoD(strip)) strips.add(name(strip).slice(0, 70)); continue }
            // Off-canvas panels parked past the edge while closed.
            if ((cs.position === "fixed" || cs.position === "absolute") && r.left >= vw) continue
            // Visually hidden text (sr-only) is clipped to 1 px.
            if (r.width <= 1 && r.height <= 1) continue
            wide.push(`${name(el)} right=${Math.round(r.right)}`)
          }
          // The page's main area must not become the sideways scroller itself.
          const main = document.querySelector("main")
          if (main && main.scrollWidth > main.clientWidth + 1) boxes.push(`main scrolls ${main.scrollWidth - main.clientWidth}px sideways`)
          return { scrollWidth: document.documentElement.scrollWidth, vw, wide: wide.slice(0, 8), boxes, strips: [...strips] }
        })
        // The top bar's controls stay usable: none squeezed to nothing or pushed off the screen.
        const chrome = await page.evaluate(() =>
          ["nav-toggle", "account-identity"].flatMap((id) => {
            const el = document.querySelector<HTMLElement>(`[data-testid="${id}"]`)
            if (!el) return []
            const r = el.getBoundingClientRect()
            const vw = document.documentElement.clientWidth
            return r.width >= 44 && r.height >= 44 && r.left >= 0 && r.right <= vw + 1 ? [] : [`${id}: ${Math.round(r.left)}..${Math.round(r.right)} x ${Math.round(r.height)} in ${vw}`]
          }),
        )
        expect(chrome, "top bar controls fit and keep a 44 px target").toEqual([])
        test.info().annotations.push({ type: "overflow", description: JSON.stringify(overflow) })
        if (overflow.strips.length) test.info().annotations.push({ type: "sideways strips (design review)", description: overflow.strips.join(" | ") })
        expect(overflow.scrollWidth, `page scrolls sideways: ${JSON.stringify(overflow.wide, null, 2)}`).toBeLessThanOrEqual(overflow.vw)
        // Content cut off at the edge (a page that hides its sideways overflow) fails 1.4.10 too.
        expect(overflow.wide, "nothing runs past the right edge").toEqual([])
        expect(overflow.boxes, "the main area doesn't scroll sideways").toEqual([])
      })
    }
  }
})
