import fs from "node:fs"
import { expect, test, type Page } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../../../../e2e/helpers/auth"

// Signed-in Goal measurement readback on the DISPOSABLE stack. The three Goals and their ledger rows are
// SEEDED evidence (goal_readback_seed.py, using Core's consumer fixture writers), not M1 outcomes.
// For each case: the authorized /progress response the page itself fetched, and the rendered Goal row.
// The independent PostgreSQL readback is taken outside the browser (goal_readback_check.py).

type Login = { email: string; password: string }
type Case = { goalId: string; statement?: string }
const LABEL: Record<string, string> = { partial: "partial", terminal_no_credit: "terminal no-credit", fully_credited: "fully credited" }
const statementOf = (name: string, c: Case) => c.statement ?? `Resolve 10 more tickets within SLA this month (seeded readback, ${LABEL[name]})`
const session = JSON.parse(fs.readFileSync(process.env.GOAL_READBACK_SESSION ?? "", "utf-8")) as {
  seeded: true; owner: Login; outsider: Login; orgId: string; orgName: string; otherOrgId: string
  cases: Record<string, Case>
}
const shots = process.env.GOAL_READBACK_SHOTS_DIR ?? ""
const evidencePath = process.env.GOAL_READBACK_EVIDENCE ?? ""

const main = (page: Page) => page.locator("main").first()

async function blockNonLoopback(page: Page, egress: string[]) {
  await page.context().route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => {
    egress.push(new URL(route.request().url()).host)
    return route.abort("blockedbyclient")
  })
}

test("signed-in Goal rows match /progress; outsider refused", async ({ browser }) => {
  expect(session.seeded).toBe(true)
  const evidence: Record<string, unknown> = { seeded: true, cases: {} as Record<string, unknown> }
  const egress: string[] = []
  const consoleErrors: string[] = []

  // Owner
  const ctx = await browser.newContext()
  const page = await ctx.newPage()
  await blockNonLoopback(page, egress)
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text().slice(0, 300)) })
  const progress = new Map<string, { status: number; body: Record<string, unknown> }>()
  page.on("response", async (r) => {
    const m = r.url().match(/\/api\/goals\/objectives\/([0-9a-f-]{36})\/progress/)
    if (m && r.request().method() === "GET") {
      try { progress.set(m[1], { status: r.status(), body: await r.json() }) } catch { /* non-JSON */ }
    }
  })
  await loginWithPassword(page, session.owner.email, session.owner.password)
  await setSelectedOrg(page, session.orgId, session.orgName)
  await page.goto("/goals")
  for (const [name, c] of Object.entries(session.cases)) {
    const row = main(page).getByRole("listitem", { name: statementOf(name, c), exact: true })
    await expect(row).toBeVisible()
    const sub = row.locator(".go-sub2").first()
    await expect(sub).not.toHaveText(/Reading verified progress/)
    await expect.poll(() => progress.has(c.goalId)).toBeTruthy()
    // What a user sees over the first 5 s after the row stops loading (sampled every 250 ms).
    const timeline: Array<{ ms: number; text: string }> = []
    const t0 = Date.now()
    while (Date.now() - t0 < 5_000) {
      const text = (await sub.innerText()).trim()
      if (timeline.at(-1)?.text !== text) timeline.push({ ms: Date.now() - t0, text })
      await page.waitForTimeout(250)
    }
    const p = progress.get(c.goalId)!
    const b = p.body as Record<string, unknown>
    ;(evidence.cases as Record<string, unknown>)[name] = {
      goalId: c.goalId,
      route: { status: p.status, attributedToObjective: b.attributedToObjective,
        actionsAwaitingVerification: b.actionsAwaitingVerification,
        measurementsAwaitingVerification: b.measurementsAwaitingVerification,
        measurementsClosedWithoutCredit: b.measurementsClosedWithoutCredit,
        verifiedWithoutReceipt: b.verifiedWithoutReceipt, current: b.current, target: b.target, remaining: b.remaining,
        metricKey: b.metricKey },
      rendered: { timeline, sub: (await sub.innerText()).trim(), num: (await row.locator(".go-num").first().innerText().catch(() => "")).replace(/\s+/g, " ").trim() },
    }
  }
  if (shots) await page.screenshot({ path: `${shots}/goal-rows.png`, fullPage: true })

  // Detail page of the terminal case: the separate pending / closed-without-credit stats.
  const t = session.cases.terminal_no_credit
  await page.goto(`/goals/${t.goalId}`)
  const stats = main(page).locator("dl.gl-stats").first()
  await expect(stats).toBeVisible()
  evidence.terminalDetailStats = (await stats.innerText()).replace(/\s+/g, " ").trim()
  if (shots) await page.screenshot({ path: `${shots}/goal-detail-terminal.png`, fullPage: true })
  await ctx.close()

  // Outsider: signed in to their own workspace, opening the owner's Goal through the normal path.
  const octx = await browser.newContext()
  const opage = await octx.newPage()
  await blockNonLoopback(opage, egress)
  const outsiderReads: Array<{ url: string; status: number }> = []
  opage.on("response", (r) => {
    if (/\/api\/goals\/objectives\/[0-9a-f-]{36}\/progress|\/api\/goals\//.test(r.url()))
      outsiderReads.push({ url: new URL(r.url()).pathname, status: r.status() })
  })
  const otherOrgs = session.otherOrgId
  await loginWithPassword(opage, session.outsider.email, session.outsider.password)
  await setSelectedOrg(opage, otherOrgs, "Outsider workspace")
  await opage.goto(`/goals/${session.cases.fully_credited.goalId}`)
  await expect(main(opage)).toBeVisible()
  await expect.poll(() => outsiderReads.length, { timeout: 60_000 }).toBeGreaterThan(0)
  await opage.waitForTimeout(3000)
  const otext = (await main(opage).innerText()).replace(/\s+/g, " ")
  evidence.outsider = {
    reads: outsiderReads,
    sawOwnerStatement: Object.entries(session.cases).some(([n, c]) => otext.includes(statementOf(n, c))),
    sawCredit: /Verified in the source system|still being confirmed|closed without credit/.test(otext),
    excerpt: otext.slice(0, 240),
  }
  if (shots) await opage.screenshot({ path: `${shots}/outsider-goal.png`, fullPage: true })
  await octx.close()

  evidence.nonLoopbackBlocked = egress
  evidence.consoleErrors = consoleErrors.filter((e) => !/ERR_BLOCKED_BY_CLIENT/.test(e))
  if (evidencePath) fs.writeFileSync(evidencePath, JSON.stringify(evidence, null, 2))

  const cases = evidence.cases as Record<string, { route: Record<string, unknown>; rendered: { sub: string } }>
  expect(cases.partial.rendered.sub).toBe("1 measurement still being confirmed")
  expect(cases.terminal_no_credit.rendered.sub).toBe("2 measurements closed without credit")
  expect(cases.fully_credited.rendered.sub).toBe("Verified in the source system")
  expect((evidence.outsider as { sawOwnerStatement: boolean }).sawOwnerStatement).toBe(false)
  expect((evidence.outsider as { sawCredit: boolean }).sawCredit).toBe(false)
})
