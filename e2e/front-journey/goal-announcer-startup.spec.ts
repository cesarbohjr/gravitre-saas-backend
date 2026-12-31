import { expect, test, type Page } from "@playwright/test"
import { goalProgress, installOverrides, me, persona, scopes } from "./fixtures"

/**
 * Directive 7658688854. The Goal announcer must stay one mounted region from loading to the outcome once React
 * owns it, whether startup re-resolves the same workspace (the existing fixture: the harness's demo org id is
 * dropped by the product's startup purge and selected again) or the workspace is stable from the first render
 * (a non-demo org). What may differ is only the server node before hydration: on the dev server that segment can
 * be discarded and client-rendered (~0.5 s after load) in either setup, which is why the announcement checks
 * probe the hydrated region. A real workspace change still remounts (goal-workspace-switch covers that).
 * Local fixtures; not signed-in proof.
 */
const PROGRESS = "/api/goals/objectives/goal_overdue/progress"
const STABLE = "00000000-0000-0000-0000-0000000000c1"
const HOLD_MS = 3000
const body = { ...goalProgress({ attributed: {}, status: "available" }), actionsAwaitingVerification: 0, linkedRecords: { status: "available", truncated: false, runs: [] } }

async function record(page: Page, stable: boolean) {
  await page.addInitScript(({ stable, STABLE }) => {
    const w = window as unknown as { __orgWrites: string[]; __unmountedHydrated: number; __serverNodesReplaced: number }
    w.__orgWrites = []; w.__unmountedHydrated = 0; w.__serverNodesReplaced = 0
    const set = Storage.prototype.setItem, rem = Storage.prototype.removeItem
    Storage.prototype.setItem = function (k: string, v: string) {
      if (k === "gravitre:selectedOrg") {
        // Stable setup: the harness seeds the demo id; keep one non-demo workspace from the first render instead.
        if (stable && v.includes("00000000-0000-0000-0000-000000000001")) v = JSON.stringify({ id: STABLE, name: "Northwind Logistics" })
        w.__orgWrites.push(`set ${(JSON.parse(v) as { id: string }).id.slice(-3)}`)
      }
      return set.call(this, k, v)
    }
    Storage.prototype.removeItem = function (k: string) { if (k === "gravitre:selectedOrg") w.__orgWrites.push("remove"); return rem.call(this, k) }
    const hydrated = (el: Element) => Object.keys(el).some((key) => key.startsWith("__reactFiber"))
    // React removes its keys from a node it unmounts, so remember whether the current node was ever hydrated.
    let node: Element | null = null
    let nodeWasHydrated = false
    const check = () => {
      if (node && hydrated(node)) nodeWasHydrated = true
      const now = document.querySelector('[data-testid="goal-announcer"]')
      if (now === node) return
      if (node) { if (nodeWasHydrated) w.__unmountedHydrated += 1; else w.__serverNodesReplaced += 1 }
      node = now
      nodeWasHydrated = Boolean(now && hydrated(now))
    }
    new MutationObserver(check).observe(document, { childList: true, subtree: true })
    setInterval(check, 25)
  }, { stable, STABLE })
}

for (const setup of ["existing fixture (same workspace re-resolved at startup)", "single stable workspace"] as const) {
  test(`announcer stays mounted after hydration from loading to outcome: ${setup}`, async ({ page }) => {
    const stable = setup === "single stable workspace"
    await record(page, stable)
    await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
    await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
    const workspace = stable
      ? { "/api/auth/me": { body: me("owner", { orgId: STABLE, organizations: [{ id: STABLE, role: "owner" }] }) }, "/api/organizations": { body: { organizations: [{ id: STABLE, name: "Northwind Logistics", role: "owner" }] } } }
      : {}
    await installOverrides(page, { ...persona.smbOwner, ...workspace, [PROGRESS]: { body, delayMs: HOLD_MS } })
    await page.goto("/e2e/shots/goal-detail")
    // In the page itself: while the page streams in, the part not yet shown can hold a second, hidden copy that nobody is read.
    const announcer = page.getByRole("main").getByTestId("goal-announcer")
    await expect(announcer).toHaveText("Loading goal progress")
    await expect(page.getByRole("status").filter({ hasText: "Loading goal progress" }), "read out twice").toHaveCount(1) // By role, so only what a screen reader gets.
    await expect(announcer).toHaveText(/^Goal progress loaded: /, { timeout: HOLD_MS + 10_000 })
    await page.waitForTimeout(500) // let any late re-render land before reading the record
    await expect(page.getByTestId("goal-announcer"), "a second copy was left behind").toHaveCount(1)
    const rec = await page.evaluate(() => { const w = window as unknown as { __orgWrites: string[]; __unmountedHydrated: number }; return { writes: w.__orgWrites, unmountedHydrated: w.__unmountedHydrated } })
    expect(rec.unmountedHydrated, "a hydrated announcer was remounted").toBe(0)
    // The read was held once and released once, with the workspace each setup resolves to.
    const orgs = (await scopes(page, `GET ${PROGRESS}`)).map((s) => s.org)
    expect(orgs).toEqual([stable ? STABLE : "00000000-0000-0000-0000-000000000001"])
    if (stable) expect(rec.writes.includes("remove")).toBe(false)
    else expect(rec.writes).toContain("remove") // the existing fixture really does drop and re-select the same workspace
  })
}
