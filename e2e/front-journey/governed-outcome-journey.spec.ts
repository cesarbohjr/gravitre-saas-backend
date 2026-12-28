import { expect, test, type Page } from "@playwright/test"
import {
  calls,
  enterpriseReads,
  goalProgress,
  installOverrides,
  noHorizontalOverflow,
  persona,
  setReplies,
  suggestion,
  toastOverlapWithBottomNav,
  type Overrides,
} from "./fixtures"

/**
 * FRONT-005 rendered journey on ISOLATED LOCAL FIXTURES (source 032591ae + Front correction).
 * Personas: SMB member and owner, MSP operator inside a client org, enterprise admin whose
 * authority changes. Core enforcement is not exercised here (no backend): this proves what the
 * Front shows and asks for. Authenticated isolated acceptance is still required.
 */
const SHOTS = "test-results-front-journey"

const consoleErrors = new WeakMap<Page, string[]>()

async function open(page: Page, path: string, overrides: Overrides) {
  const errors: string[] = []
  consoleErrors.set(page, errors)
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  page.on("console", (msg) => {
    if (msg.type() === "error") errors.push(msg.text())
  })
  // Isolation: nothing leaves localhost. Blocked hosts are recorded on the test, not hidden.
  const external = new Set<string>()
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => {
    external.add(new URL(route.request().url()).host)
    return route.abort("blockedbyclient")
  })
  page.on("close", () => {
    if (external.size) test.info().annotations.push({ type: "external-host-blocked", description: [...external].join(", ") })
  })
  // Vercel's analytics scripts are served by Vercel's edge, not by `next start`: answer them with
  // an empty script locally and record it, instead of reading their 404s as page errors.
  await page.route("**/_vercel/**", (route) => {
    test.info().annotations.push({ type: "vercel-edge-stubbed", description: new URL(route.request().url()).pathname })
    return route.fulfill({ status: 200, contentType: "text/javascript", body: "" })
  })
  await installOverrides(page, overrides)
  await page.goto(path)
}

async function snap(page: Page, name: string) {
  const project = test.info().project.name
  await page.screenshot({ path: `e2e/front-journey/results/${project}-${name}.png`, fullPage: false })
}

async function expectFits(page: Page) {
  const { scrollWidth, innerWidth } = await noHorizontalOverflow(page)
  expect(scrollWidth, "no horizontal scroll").toBeLessThanOrEqual(innerWidth + 1)
}

/**
 * Errors that are product defects. Excluded, and listed in the handoff: dev-server noise, and
 * React's dev warning about the /e2e/shots layout's own inline bootstrap <script> (harness only).
 */
const HARNESS_NOISE =
  /net::ERR_BLOCKED_BY_CLIENT|Download the React DevTools|\[Fast Refresh\]|webpack-hmr|Failed to load resource: net::ERR_CONNECTION_REFUSED|Encountered a script tag while rendering React component/
function productErrors(page: Page): string[] {
  return (consoleErrors.get(page) ?? []).filter((text) => !HARNESS_NOISE.test(text))
}

test.describe("Goal ledger: pending, declined, uncertain and measured states (SMB owner)", () => {
  test("a completed run or confirmed ticket action shows no SLA progress before measurement", async ({ page }) => {
    await open(page, "/e2e/shots/goal-detail", {
      ...persona.smbOwner,
      "/api/goals/objectives/goal_overdue/progress": { body: goalProgress({ attributed: {}, status: "partial" }) },
    })
    await expect(page.getByRole("heading", { level: 1, name: /Resolve 95% of priority tickets/ })).toBeVisible()
    // Core's measured current is shown as Core's; nothing from runs is added to it.
    const stats = page.locator(".gl-stats")
    await expect(stats.getByText("Confirmed from this goal’s Plays")).toBeVisible()
    await expect(stats.locator("dd").nth(1)).toHaveText("Unknown")
    await expect(stats.locator("dd").nth(2)).toHaveText("1")
    const ledger = page.locator("#ledger")
    await expect(ledger.getByText("A decision is waiting on you")).toBeVisible()
    await expect(ledger.getByText("A decision was declined")).toBeVisible()
    await expect(ledger.getByText("Run cancelled")).toHaveCount(0)
    await expect(ledger.getByText(/Action confirmed in the source system\. The goal's number moves only when Core measures the outcome\./)).toBeVisible()
    await expect(ledger.getByText("Run finished with no verified outcome")).toBeVisible()
    await expect(ledger.getByText("Done, waiting for the source system to confirm")).toBeVisible()
    await expect(ledger.getByText("Run finished. Result not verified yet.")).toBeVisible()
    await expect(ledger.getByText(/this run doesn't count toward the goal/)).toBeVisible()
    await expect(page.getByRole("link", { name: "Review decision" })).toHaveAttribute("href", "/approvals?id=appr_1")
    await expectFits(page)
    await snap(page, "goal-ledger-unmeasured")
    expect(productErrors(page)).toEqual([])
  })

  test("a measured zero is shown as zero, not unknown", async ({ page }) => {
    await open(page, "/e2e/shots/goal-detail", {
      ...persona.smbOwner,
      "/api/goals/objectives/goal_overdue/progress": { body: goalProgress({ attributed: { sla_met_pct: 0 }, status: "available" }) },
    })
    const confirmed = page.locator(".gl-stats dd").nth(1)
    await expect(confirmed).toHaveText(/^0/)
    await expect(confirmed).not.toHaveText(/Unknown|Incomplete/)
    await snap(page, "goal-ledger-measured-zero")
    expect(productErrors(page)).toEqual([])
  })

  test("a signed incomplete total is marked incomplete and not a bound", async ({ page }) => {
    await open(page, "/e2e/shots/goal-detail", {
      ...persona.smbOwner,
      "/api/goals/objectives/goal_overdue/progress": { body: goalProgress({ attributed: { sla_met_pct: -2 }, status: "partial" }) },
    })
    await expect(page.locator(".gl-stats dd").nth(1)).toHaveText(/-2.*Incomplete|−2.*Incomplete/)
    await expect(page.getByText(/may raise or lower it/)).toBeVisible()
    await snap(page, "goal-ledger-signed-incomplete")
  })
})

test.describe("Recommendation dismiss follows Core's admin rule (SMB)", () => {
  test("a member can read recommendations but gets no dismiss control", async ({ page }) => {
    await open(page, "/e2e/shots/connectors", {
      ...persona.smbMember,
      "/api/enterprise/integration-suggestions": { body: { suggestions: [suggestion], count: 1 } },
    })
    const section = page.getByRole("region", { name: "Recommended connectors" })
    await expect(section.getByText(suggestion.title)).toBeVisible()
    await expect(section.getByRole("button", { name: `Dismiss ${suggestion.title}` })).toHaveCount(0)
    await expectFits(page)
    await snap(page, "connectors-member-no-dismiss")
  })

  test("an owner whose role is withdrawn sees the refusal, the card back, and no retry", async ({ page }) => {
    await open(page, "/e2e/shots/connectors", {
      ...persona.smbOwner,
      "/api/enterprise/integration-suggestions": { body: { suggestions: [suggestion], count: 1 } },
      [`POST /api/enterprise/integration-suggestions/${suggestion.id}/dismiss`]: { status: 403, body: { detail: "Admin role required" } },
    })
    const section = page.getByRole("region", { name: "Recommended connectors" })
    const dismiss = section.getByRole("button", { name: `Dismiss ${suggestion.title}` })
    await expect(dismiss).toHaveCount(1)
    // Authority changes in Core before the click; the next role read returns member.
    await setReplies(page, persona.smbMember)
    await dismiss.focus()
    await page.keyboard.press("Enter")
    await expect(page.getByText("Only workspace admins can dismiss recommendations. Your access may have changed.")).toBeVisible()
    expect(await toastOverlapWithBottomNav(page), "settled toast clear of the mobile bottom nav").toBe(0)
    await expect(section.getByText(suggestion.title)).toBeVisible()
    await expect(dismiss).toHaveCount(0)
    // Focus stays in the section instead of falling back to the page.
    await expect(section.getByRole("heading", { name: "Recommended for you" })).toBeFocused()
    expect(await calls(page, `POST /api/enterprise/integration-suggestions/${suggestion.id}/dismiss`)).toBe(1)
    await snap(page, "connectors-owner-403-recovered")
    expect(productErrors(page)).toEqual([])
  })
})

test.describe("Enterprise command center (MSP and enterprise)", () => {
  test("an MSP owner inside a client org where they are a member gets an accessible denial", async ({ page }) => {
    await open(page, "/e2e/shots/settings-enterprise?section=command-center", { ...persona.mspOperatorInClient, ...enterpriseReads })
    await expect(page.getByText("Enterprise settings are only available to workspace owners and admins.", { exact: false })).toBeVisible()
    await expect(page.getByRole("button", { name: "Scan audit data" })).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Record snapshot" })).toHaveCount(0)
    await expectFits(page)
    await snap(page, "enterprise-msp-client-denied")
  })

  test("an admin keeps read access after a 403 removes the maintenance controls, with no retry", async ({ page }) => {
    await open(page, "/e2e/shots/settings-enterprise?section=command-center", {
      ...persona.enterpriseAdmin,
      ...enterpriseReads,
      "POST /api/enterprise/integration-suggestions/scan": { status: 403, body: { detail: "Admin role required" } },
    })
    await expect(page.getByRole("heading", { name: "Recommendations" })).toBeVisible()
    const recs = page.locator("section", { has: page.getByRole("heading", { name: "Recommendations" }) })
    const scan = page.getByRole("button", { name: "Scan audit data" })
    await expect(scan).toBeVisible()
    await expect(page.getByRole("button", { name: "Record snapshot" })).toBeVisible()
    await expect(recs.getByRole("button", { name: "Dismiss" })).toBeVisible()
    await snap(page, "enterprise-admin-controls")
    // Core withdraws the role: lite-membership still says admin (department manager), auth/me says member.
    await setReplies(page, { "/api/auth/me": persona.smbMember["/api/auth/me"] })
    await scan.click()
    await expect(page.getByText("Only workspace admins can do this. Your access may have changed.")).toBeVisible()
    expect(await toastOverlapWithBottomNav(page), "settled toast clear of the mobile bottom nav").toBe(0)
    await expect(page.getByRole("button", { name: "Scan audit data" })).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Record snapshot" })).toHaveCount(0)
    await expect(recs.getByRole("button", { name: "Dismiss" })).toHaveCount(0)
    // The refused control is gone; focus moves to the section heading rather than the page.
    await expect(recs.getByRole("heading", { name: "Recommendations" })).toBeFocused()
    // Reading stays: the recommendation and its Apply action remain.
    await expect(recs.getByText(suggestion.title, { exact: false })).toBeVisible()
    await expect(recs.getByRole("button", { name: "Apply" })).toBeVisible()
    expect(await calls(page, "POST /api/enterprise/integration-suggestions/scan")).toBe(1)
    await expectFits(page)
    await snap(page, "enterprise-admin-403-read-only")
    expect(productErrors(page)).toEqual([])
  })
  test("on a notched phone with a slow CPU, the refusal toast settles clear of the bottom nav", async ({ page }, info) => {
    test.skip(info.project.name !== "mobile-chromium", "mobile bottom nav only")
    const cdp = await page.context().newCDPSession(page)
    // A 34 px bottom safe area (home indicator) and a 6x slower CPU, like a loaded CI runner.
    await cdp.send("Emulation.setSafeAreaInsetsOverride" as never, { insets: { bottom: 34, bottomMax: 34 } } as never)
    await cdp.send("Emulation.setCPUThrottlingRate", { rate: 6 })
    await open(page, "/e2e/shots/settings-enterprise?section=command-center", {
      ...persona.enterpriseAdmin,
      ...enterpriseReads,
      "POST /api/enterprise/integration-suggestions/scan": { status: 403, body: { detail: "Admin role required" } },
    })
    const scan = page.getByRole("button", { name: "Scan audit data" })
    await expect(scan).toBeVisible()
    const navHeight = await page.locator("[data-mobile-bottom-nav]").evaluate((nav) => nav.getBoundingClientRect().height)
    expect(navHeight, "nav grows by the safe area (57 px + 34 px)").toBe(91)
    await setReplies(page, { "/api/auth/me": persona.smbMember["/api/auth/me"] })
    await scan.focus()
    await page.keyboard.press("Enter")
    await expect(page.getByText("Only workspace admins can do this. Your access may have changed.")).toBeVisible()
    expect(await toastOverlapWithBottomNav(page), "settled toast clear of the safe-area nav").toBe(0)
    const recs = page.locator("section", { has: page.getByRole("heading", { name: "Recommendations" }) })
    await expect(recs.getByRole("heading", { name: "Recommendations" })).toBeFocused()
    expect(await calls(page, "POST /api/enterprise/integration-suggestions/scan")).toBe(1)
    await snap(page, "enterprise-admin-403-notched-slow-cpu")
    expect(productErrors(page)).toEqual([])
  })
})
