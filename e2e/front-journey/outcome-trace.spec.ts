import { expect, test, type Page } from "@playwright/test"
import { goalProgress, installOverrides, noHorizontalOverflow, persona, type Overrides } from "./fixtures"

/**
 * The Goal's outcome trace on ISOLATED LOCAL FIXTURES (mocked, not Core's joined proof):
 * per run, what was proposed, decided, confirmed by the provider and measured for the goal.
 * A confirmed ticket update must not read as an SLA result; unknown proof is never zero or failure.
 * Runs on the desktop and phone projects, with keyboard and accessible-name checks.
 */
const HARNESS_NOISE =
  /net::ERR_BLOCKED_BY_CLIENT|Download the React DevTools|\[Fast Refresh\]|webpack-hmr|Failed to load resource|Encountered a script tag while rendering React component/
const PROGRESS = "/api/goals/objectives/goal_overdue/progress"

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => m.type() === "error" && !HARNESS_NOISE.test(m.text()) && errors.push(m.text()))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  await installOverrides(page, overrides)
  await page.goto("/e2e/shots/goal-detail")
  await expect(page.getByRole("heading", { level: 1, name: /Resolve 95% of priority tickets/ })).toBeVisible()
  return errors
}

const entry = (page: Page, title: string | RegExp) => page.locator("#ledger li.gl-entry", { has: page.getByRole("link", { name: title }) })
const trace = (page: Page, title: string | RegExp) => entry(page, title).getByRole("list", { name: "What happened with this run" })

test.describe("Goal outcome trace (mocked fixtures)", () => {
  test("each run shows proposed, decision, provider confirmation and goal measurement, honestly", async ({ page }, info) => {
    const errors = await open(page, { ...persona.smbOwner, [PROGRESS]: { body: goalProgress({ attributed: {}, status: "partial" }) } })

    // Verified ticket update: confirmed with its receipt, but not an SLA result before measurement.
    const ticket = trace(page, "1 verified success")
    await expect(ticket.getByRole("listitem")).toHaveText([
      /Proposed\s+A Play proposed this run for the goal/,
      /Decision\s+Approved/,
      /Provider confirmation\s+Confirmed by the source system · receipt rcpt_1 · /,
      /Goal measurement\s+Counts only when Core measures the goal/,
    ])
    await expect(page.locator(".gl-stats dd").nth(1)).toHaveText("Unknown")

    // Waiting on the person: the action is theirs, nothing confirmed or counted.
    await expect(trace(page, "A decision is waiting on you").getByRole("listitem").nth(1)).toHaveText(/Decision\s+Waiting on you/)
    await expect(trace(page, "A decision is waiting on you").getByRole("listitem").nth(3)).toHaveText(/Not counted until the source system confirms a change/)
    // Declined stops at the decision.
    await expect(trace(page, "A decision was declined").getByRole("listitem").nth(1)).toHaveText(/Decision\s+Declined\. Nothing more runs/)
    // Waiting for the provider after the write.
    await expect(trace(page, "Done, waiting for the source system to confirm").getByRole("listitem").nth(2)).toHaveText(/Waiting for the source system/)
    // Unknown proof stays unknown: not zero, not failure.
    const unknown = trace(page, "Run finished. Result not verified yet.").getByRole("listitem").nth(2)
    await expect(unknown).toHaveText(/Proof unavailable\. Unknown, not a failure/)
    await expect(unknown).not.toHaveText(/\b0\b|failed/i)

    // Nowhere on the page does a run claim to have met the SLA or moved the number.
    await expect(page.locator("#ledger")).not.toContainText(/SLA met|counted toward the goal|moved the goal/i)
    // The goal's freshness is Core's time only (this fixture sends none for a verified value).
    await expect(page.locator(".gl-fresh")).toHaveText("Verification time not reported")

    const { scrollWidth, innerWidth } = await noHorizontalOverflow(page)
    expect(scrollWidth).toBeLessThanOrEqual(innerWidth + 1)
    await entry(page, "1 verified success").scrollIntoViewIfNeeded()
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-goal-outcome-trace.png` })
    expect(errors).toEqual([])
  })

  test("replay: the same receipt is shown once, counted once, and the repeat is said", async ({ page }) => {
    const base = goalProgress({ attributed: {}, status: "partial" })
    const ticket = base.linkedRecords.runs.find((r) => r.runId === "run_ticket")!
    const replayed = {
      ...base,
      linkedRecords: {
        ...base.linkedRecords,
        runs: [
          // The replayed response lists the same outcome twice on the run...
          { ...ticket, verifiedOutcomes: [...ticket.verifiedOutcomes, ...ticket.verifiedOutcomes] },
          // ...and Core also linked an older run carrying the same receipt.
          { ...ticket, runId: "run_ticket_replay", playRunId: "prun_3b" },
        ],
      },
    }
    const errors = await open(page, { ...persona.smbOwner, [PROGRESS]: { body: replayed } })
    await expect(entry(page, "1 verified success")).toHaveCount(1)
    await expect(page.getByRole("link", { name: /verified successes/ })).toHaveCount(0)
    const repeat = trace(page, "Same result as a newer run").getByRole("listitem")
    await expect(repeat.nth(2)).toHaveText(/Same receipt as a newer run listed here: one result, not two · receipt rcpt_1/)
    await expect(repeat.nth(3)).toHaveText(/Not counted again/)
    await expect(page.getByRole("button", { name: /^Verified/ })).toContainText("1")
    await expect(page.getByRole("note").filter({ hasText: "A receipt appears on more than one run" })).toBeVisible()
    expect(errors).toEqual([])
  })

  test("several outcomes on one receipt read as one write, not several", async ({ page }, info) => {
    const base = goalProgress({ attributed: {}, status: "partial" })
    const ticket = base.linkedRecords.runs.find((r) => r.runId === "run_ticket")!
    const outcome = ticket.verifiedOutcomes![0]
    const multi = {
      ...base,
      linkedRecords: {
        ...base.linkedRecords,
        runs: [{ ...ticket, verifiedOutcomes: ["out_1", "out_2", "out_3"].map((outcomeId) => ({ ...outcome, outcomeId })) }],
      },
    }
    const errors = await open(page, { ...persona.smbOwner, [PROGRESS]: { body: multi } })
    await expect(entry(page, "1 verified success")).toHaveCount(1)
    await expect(page.getByRole("link", { name: /3 verified successes/ })).toHaveCount(0)
    await expect(entry(page, "1 verified success")).toContainText("Its receipt carries 3 outcomes; that is one write, not 3.")
    await expect(trace(page, "1 verified success").getByRole("listitem").nth(2)).toHaveText(/one write, 3 outcomes on its receipt · receipt rcpt_1/)
    await entry(page, "1 verified success").scrollIntoViewIfNeeded()
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-goal-one-receipt-one-write.png` })
    expect(errors).toEqual([])
  })

  test("keyboard: the trace adds no tab stops, and each run's link is reachable in order", async ({ page }, info) => {
    await open(page, { ...persona.smbOwner, [PROGRESS]: { body: goalProgress({ attributed: {}, status: "partial" }) } })
    const focusableInTraces = await page.locator("#ledger .gl-trace").evaluateAll(
      (lists) => lists.flatMap((l) => [...l.querySelectorAll("a,button,input,select,textarea,[tabindex]")]).length,
    )
    expect(focusableInTraces).toBe(0)
    // Tab from the ledger heading's filters into the list: the first run link is reached, then the next.
    const links = page.locator("#ledger .gl-entry h3 a")
    const first = links.first()
    await first.focus()
    await expect(first).toBeFocused()
    const order: string[] = []
    for (let i = 0; i < 4; i++) {
      order.push((await page.evaluate(() => document.activeElement?.textContent ?? "")).trim())
      await page.keyboard.press("Tab")
    }
    expect(order[0]).toBe("A decision is waiting on you")
    expect(order).toContain("A decision was declined")
    // Performance observation (not a budget): navigation timing of this local production build.
    const nav = await page.evaluate(() => {
      const n = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined
      return n ? { domContentLoaded: Math.round(n.domContentLoadedEventEnd), load: Math.round(n.loadEventEnd) } : null
    })
    info.annotations.push({ type: "perf-observation", description: `goal-detail ${info.project.name}: ${JSON.stringify(nav)}` })
  })
})
