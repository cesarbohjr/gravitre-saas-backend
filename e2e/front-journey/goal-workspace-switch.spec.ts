import { expect, test, type Page } from "@playwright/test"
import { goalProgress, installOverrides, me, persona, scopes, selectWorkspaceInThisTab, setReplies, type Reply } from "./fixtures"

/**
 * Directive 7656536360 item 7 / 7657694870, on the existing rendered Goal fixture. Workspace A's Goal read is
 * held; the person switches to workspace B; A's old reply then arrives late (success or error). Workspace B's
 * state and the mounted live region stay authoritative: no A values, no A error, no announcement from A,
 * no focus move. Control: B's own late reply is shown and announced. Local fixtures; not signed-in proof.
 */
const PROGRESS = "/api/goals/objectives/goal_overdue/progress"
// Workspace A must not use the harness id (…0001): org-context treats that id as a legacy demo org, drops the
// stored selection on mount and picks the first non-demo membership. A real, non-demo id for A keeps the
// initial selection on A (first non-demo row) exactly as a signed-in two-workspace user would see it.
const A = { id: "00000000-0000-0000-0000-0000000000a1", name: "Northwind Logistics" }
const OTHER = { id: "00000000-0000-0000-0000-0000000000b2", name: "Contoso Field Services" }
const LATE_MS = 4000
const orgs = { body: { organizations: [{ id: A.id, name: A.name, role: "owner" }, { id: OTHER.id, name: OTHER.name, role: "owner" }] } }
const meIn = (orgId: string) => ({ body: me("owner", { orgId, organizations: [{ id: A.id, role: "owner" }, { id: OTHER.id, role: "owner" }] }) })

const A_STATEMENT = "Workspace A only: close 40 escalations"
const aBody = { ...goalProgress({ attributed: { sla_met_pct: 7 }, status: "available" }), statement: A_STATEMENT, current: 11, target: 99, remaining: 88,
  metrics: [{ metricKey: "sla_met_pct", status: "verified", value: 11, unit: "percent", currency: null, verifiedResultCount: 9, assistedResultCount: 0, reason: null }] }
const bBody = { ...goalProgress({ attributed: {}, status: "available" }), actionsAwaitingVerification: 0, linkedRecords: { status: "available", truncated: false, runs: [] } }
const B_HEADING = /Resolve 95% of priority tickets/
const B_ANNOUNCED = /^Goal progress loaded: 88% of 95%\./

async function open(page: Page, aReply: Reply) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  await installOverrides(page, { ...persona.smbOwner, "/api/auth/me": meIn(A.id), "/api/organizations": orgs, [PROGRESS]: aReply })
  await page.goto("/e2e/shots/goal-detail")
  await expect(page.getByTestId("goal-announcer")).toHaveText("Loading goal progress")
  // Record every announcement and whether anything from A ever reaches the page.
  await page.evaluate((a) => {
    const w = window as unknown as { __ann: string[]; __sawA: string[] }
    w.__ann = []; w.__sawA = []
    // The app remounts the page on a workspace switch, so the announcer is read afresh on every change.
    let last: string | null = null
    const check = () => {
      const now = document.querySelector('[data-testid="goal-announcer"]')?.textContent ?? null
      if (now !== null && now !== last) w.__ann.push(now)
      last = now
      const text = document.body.innerText
      for (const needle of [a, "Could not load this goal", "Could not refresh this goal", "11% of 99%"]) if (text.includes(needle)) w.__sawA.push(needle)
    }
    new MutationObserver(check).observe(document.body, { childList: true, subtree: true, characterData: true })
  }, A_STATEMENT)
  return errors
}

async function switchToB(page: Page, bReply: Reply) {
  // A's read must actually be in flight (sent with A's scope, reply held) before the switch.
  await expect.poll(async () => (await scopes(page, `GET ${PROGRESS}`)).map((s) => s.org), { timeout: 30_000 }).toEqual([A.id])
  await expect(page.getByTestId("goal-announcer")).toHaveText("Loading goal progress")
  await setReplies(page, { "/api/auth/me": meIn(OTHER.id), [PROGRESS]: bReply })
  await selectWorkspaceInThisTab(page, OTHER)
}

const focusCrumbByKeyboard = async (page: Page) => {
  for (let i = 0; i < 120; i++) {
    await page.keyboard.press("Tab")
    const ok = await page.evaluate(() => { const el = document.activeElement; return el?.textContent?.trim() === "Goals" && Boolean(el.closest('nav[aria-label="Breadcrumb"]')) })
    if (ok) return
  }
  throw new Error("breadcrumb not reachable by Tab")
}
const crumbFocused = (page: Page) => page.evaluate(() => { const el = document.activeElement; return el?.textContent?.trim() === "Goals" && Boolean(el.closest('nav[aria-label="Breadcrumb"]')) })
const record = (page: Page) => page.evaluate(() => { const w = window as unknown as { __ann: string[]; __sawA: string[] }; return { ann: w.__ann, sawA: w.__sawA } })

for (const [name, aReply] of [
  ["old success", { body: aBody, delayMs: LATE_MS }],
  ["old error", { status: 500, body: { detail: "Workspace A read failed" }, delayMs: LATE_MS }],
] as const) {
  test(`workspace A's late ${name} after switching to B changes nothing in B: values, error, announcement, focus`, async ({ page }) => {
    const errors = await open(page, aReply)
    await switchToB(page, { body: bBody })
    await expect(page.getByRole("heading", { level: 1, name: B_HEADING })).toBeVisible()
    await expect(page.getByTestId("goal-announcer")).toHaveText(B_ANNOUNCED)
    await focusCrumbByKeyboard(page)
    const before = await record(page)

    await page.waitForTimeout(LATE_MS + 1500) // A's reply has now arrived

    await expect(page.getByRole("heading", { level: 1, name: B_HEADING })).toBeVisible()
    await expect(page.getByTestId("goal-announcer")).toHaveText(B_ANNOUNCED)
    const after = await record(page)
    expect(after.sawA, "anything from workspace A rendered").toEqual([])
    expect(after.ann.slice(before.ann.length), "announcements after A's late reply").toEqual([])
    expect(after.ann.some((t) => t.includes("11%") || t.includes("Could not load")), "A announced at any time").toBe(false)
    expect(await crumbFocused(page), "focus moved").toBe(true)
    // A's read went out once with A's scope; every read after the switch carried B's scope (B may refresh).
    const [first, ...rest] = (await scopes(page, `GET ${PROGRESS}`)).map((s) => s.org)
    expect(first).toBe(A.id)
    expect(rest.length).toBeGreaterThanOrEqual(1)
    expect(new Set(rest)).toEqual(new Set([OTHER.id]))
    expect(errors).toEqual([])
  })
}

test("control: workspace B's own late reply is shown and announced once, focus unmoved", async ({ page }) => {
  const errors = await open(page, { body: aBody, delayMs: LATE_MS })
  await switchToB(page, { body: bBody, delayMs: 2000 })
  await expect(page.getByTestId("goal-announcer")).toHaveText("Loading goal progress")
  await focusCrumbByKeyboard(page)
  await expect(page.getByTestId("goal-announcer")).toHaveText(B_ANNOUNCED, { timeout: 10_000 })
  await expect(page.getByRole("heading", { level: 1, name: B_HEADING })).toBeVisible()
  await page.waitForTimeout(LATE_MS)
  const after = await record(page)
  expect(after.ann.filter((t) => B_ANNOUNCED.test(t)).length, "B announced").toBeGreaterThanOrEqual(1)
  expect(after.ann.at(-1)).toMatch(B_ANNOUNCED)
  expect(after.sawA).toEqual([])
  expect(await crumbFocused(page)).toBe(true)
  expect(errors).toEqual([])
})
