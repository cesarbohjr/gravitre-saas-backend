import { expect, test, type Page } from "@playwright/test"
import { installOverrides, persona } from "./fixtures"

/**
 * The environment control in the top bar stays whole at common desktop widths (LOCAL FIXTURES, no backend).
 * The left cluster clips what doesn't fit, and the centre cluster (live state + command bar) doesn't shrink,
 * so a label shown without room is cut off ("Produ…") behind the centre cluster. At each width: the control
 * sits wholly inside the left cluster, clear of the centre cluster, and any environment name it shows is not
 * truncated. Staging always names itself; production may compress to its dot.
 */
const WIDTHS = [1280, 1366, 1440, 1536, 1920] as const
const ENVIRONMENTS = ["production", "staging"] as const
const PAGES = ["goal-detail", "home"] as const

type Box = { left: number; right: number; top: number; bottom: number }

async function measure(page: Page) {
  return page.evaluate(() => {
    const header = document.querySelector<HTMLElement>('[data-testid="app-top-bar"]')
    const button = header?.querySelector<HTMLElement>('button[aria-label^="Environment:"]')
    if (!header || !button) return null
    const [leftCluster, centreCluster] = Array.from(header.children) as HTMLElement[]
    const box = (el: Element): Box => {
      const r = el.getBoundingClientRect()
      return { left: r.left, right: r.right, top: r.top, bottom: r.bottom }
    }
    const label = Array.from(button.querySelectorAll<HTMLElement>("span")).find((s) => /production|staging/i.test(s.textContent ?? ""))
    const labelShown = Boolean(label && label.getBoundingClientRect().width > 0 && getComputedStyle(label).display !== "none")
    return {
      button: box(button),
      left: box(leftCluster),
      centre: box(centreCluster),
      labelShown,
      labelText: label?.textContent ?? "",
      labelClipped: labelShown && label ? label.scrollWidth > label.clientWidth + 0.5 : false,
    }
  })
}

test.describe("Top bar environment control at desktop widths", () => {
  test.beforeEach(({}, info) => {
    // Desktop engines only (Chromium always; Firefox and WebKit when FJ_ENGINES=all): each case sets its own viewport.
    test.skip(!info.project.name.startsWith("desktop-"), "viewport set per case; desktop engines only")
  })

  for (const env of ENVIRONMENTS) {
    for (const width of WIDTHS) {
      for (const shot of PAGES) {
        test(`${env} on ${shot} at ${width}px`, async ({ page }) => {
          await installOverrides(page, persona.smbOwner)
          await page.addInitScript((value: string) => window.localStorage.setItem("gravitre:selectedEnvironment", value), env)
          await page.setViewportSize({ width, height: 800 })
          const res = await page.goto(`/e2e/shots/${shot}`)
          expect(res?.status()).toBe(200)
          // The server's copy stays hidden in the page for a moment while the app takes over; only the shown one counts.
          const button = page.locator('[data-testid="app-top-bar"] button[aria-label^="Environment:"]').filter({ visible: true })
          await expect(button).toHaveAttribute("aria-label", new RegExp(`^Environment: ${env}\\.`))
          const m = await measure(page)
          expect(m, "top bar and environment control render").not.toBeNull()
          if (!m) return
          // Wholly inside the left cluster (which clips), and clear of the centre cluster.
          expect(m.button.right, "environment control cut off by the left cluster").toBeLessThanOrEqual(m.left.right + 0.5)
          expect(m.button.right, "environment control runs under the centre cluster").toBeLessThanOrEqual(m.centre.left + 0.5)
          if (env === "staging") expect(m.labelShown, "staging always names itself").toBe(true)
          if (m.labelShown) expect(m.labelClipped, `"${m.labelText}" is truncated`).toBe(false)
        })
      }
    }
  }
})
