import { expect, test, type Page } from "@playwright/test"
import { goalProgress, installOverrides, persona } from "./fixtures"

/**
 * Directive 7656536360 item 6 / 7657310762, on the existing rendered Goal fixture. Keyboard focus is held
 * while the progress read goes from loading to a stopped or a verified outcome. The change is announced
 * once, politely, by a region that stays mounted; focus does not move; no unavailable action enters the
 * tab order. Automated assertions only: this is not VoiceOver/NVDA sign-off.
 */
const PROGRESS = "/api/goals/objectives/goal_overdue/progress"
const HOLD_MS = 3000

const stoppedRun = {
  runId: "run_m1", playRunId: "p_run_m1", status: "partial_success", approvalStatus: "approved",
  approvals: [{ approvalId: "appr_m1", status: "approved" }], approvalsTruncated: false, verifiedOutcomes: [],
}
const verifiedRun = {
  runId: "run_ok", playRunId: "p_run_ok", status: "completed", approvalStatus: "approved",
  approvals: [{ approvalId: "appr_ok", status: "approved" }], approvalsTruncated: false,
  verifiedOutcomes: [{ outcomeId: "out_ok", receiptId: "rcpt_ok", verifiedAt: "2026-12-08T07:30:00Z", result: "success" }],
}

const CASES = [
  {
    name: "stopped",
    body: { ...goalProgress({ attributed: {}, status: "available" }), current: null, currentStatus: "unknown", remaining: null, actionsAwaitingVerification: 0, linkedRecords: { status: "available", truncated: false, runs: [stoppedRun] } },
    announced: /Goal progress loaded: .*Next step: A run stopped partway\./,
  },
  {
    name: "verified",
    body: { ...goalProgress({ attributed: { sla_met_pct: 1 }, status: "available" }), actionsAwaitingVerification: 0, measurementsAwaitingVerification: 0, measurementsClosedWithoutCredit: 0, linkedRecords: { status: "available", truncated: false, runs: [verifiedRun] } },
    announced: /Goal progress loaded: 88% of 95%\./,
  },
] as const

const UNAVAILABLE = /^(Approve|Resume|Review decisions?|Reject|Retry|Run again)\b/i

async function focusByKeyboard(page: Page, target: (info: { name: string; inCrumb: boolean }) => boolean) {
  for (let i = 0; i < 120; i++) {
    await page.keyboard.press("Tab")
    const info = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null
      return { name: (el?.getAttribute("aria-label") || el?.textContent || "").trim(), inCrumb: Boolean(el?.closest('nav[aria-label="Breadcrumb"]')) }
    })
    if (target(info)) return info
  }
  throw new Error("target not reachable by Tab")
}

async function tabOrder(page: Page): Promise<string[]> {
  const names: string[] = []
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur())
  for (let i = 0; i < 200; i++) {
    await page.keyboard.press("Tab")
    const name = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null
      if (!el || el === document.body) return null
      return (el.getAttribute("aria-label") || el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 80)
    })
    if (name === null) break
    if (names.length > 3 && name === names[0]) break
    names.push(name)
  }
  return names
}

for (const c of CASES) {
  test(`keyboard focus stays put while the Goal goes from loading to ${c.name}, and the outcome is announced once`, async ({ page }) => {
    await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
    await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
    await installOverrides(page, { ...persona.smbOwner, [PROGRESS]: { body: c.body, delayMs: HOLD_MS } })
    await page.goto("/e2e/shots/goal-detail")

    const announcer = page.getByTestId("goal-announcer")
    await expect(announcer).toHaveText("Loading goal progress")
    await expect(announcer).toHaveAttribute("role", "status")
    await expect(announcer).toHaveAttribute("aria-live", "polite")
    // Probe the region React owns. On the dev server the page's server HTML can be discarded and client-rendered
    // during hydration (about 0.5 s after load, with or without a workspace change), so a probe set on the server
    // node is lost with it. Wait until the region is hydrated, then require that same node to carry the outcome.
    await expect.poll(() => announcer.evaluate((el) => Object.keys(el).some((k) => k.startsWith("__reactFiber")))).toBe(true)
    const regionId = await announcer.evaluate((el) => { el.setAttribute("data-probe", "same-node"); return "same-node" })

    // Keyboard only: Tab to the breadcrumb link while the read is still held.
    await focusByKeyboard(page, (i) => i.inCrumb && i.name === "Goals")
    await expect(announcer).toHaveText("Loading goal progress")

    // Released: the same mounted region now carries the outcome.
    await expect(announcer).toHaveText(c.announced, { timeout: HOLD_MS + 10_000 })
    await expect(page.locator(`[data-probe="${regionId}"]`)).toHaveCount(1)
    await expect(page.locator('[role="status"]').filter({ hasText: "Goal progress loaded" })).toHaveCount(1)
    await expect(page.locator('[role="alert"]').filter({ hasText: "Goal progress loaded" })).toHaveCount(0)

    // Focus did not move.
    const still = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null
      return { name: el?.textContent?.trim(), inCrumb: Boolean(el?.closest('nav[aria-label="Breadcrumb"]')) }
    })
    expect(still).toEqual({ name: "Goals", inCrumb: true })

    // No unavailable action is reachable by keyboard.
    const order = await tabOrder(page)
    expect(order.length).toBeGreaterThan(3)
    expect(order.filter((n) => UNAVAILABLE.test(n)), `unavailable actions in tab order: ${order.join(" | ")}`).toEqual([])
  })
}
