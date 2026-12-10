import { existsSync, realpathSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { expect, test, type Page } from "@playwright/test"

/**
 * The desktop app's six views at the window's minimum size, in WebKit (macOS) and Chromium
 * (Windows): nothing runs past the window's edge (the shell never scrolls sideways, so anything
 * past it is cut off), axe WCAG 2.2 A/AA has no serious or critical finding, no script errors,
 * and no request to any origin but Gravitre's API and gravitre.app (the release feed).
 */
const HERE = dirname(fileURLToPath(import.meta.url))
const API = "https://gravitre-saas-backend-production.up.railway.app"
const APP = "https://gravitre.app"

/** Same axe-core the web journey and the phone use: apps/web → eslint-config-next → jsx-a11y → axe-core. */
function axePath(): string {
  const sibling = (dir: string, name: string) => realpathSync(join(realpathSync(dir), "..", name))
  const next = join(HERE, "..", "..", "web", "node_modules", "eslint-config-next")
  const file = join(sibling(sibling(next, "eslint-plugin-jsx-a11y"), "axe-core"), "axe.min.js")
  if (!existsSync(file)) throw new Error(`axe-core not found at ${file}`)
  return file
}
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]

const approval = {
  id: "ap-1", title: "Send renewal email", status: "pending", gate_type: "chat_connector_write", environment: "production",
  created_at: "2026-12-10T09:00:00Z",
  context: { action: "send_email", label: "Send email", integration: "gmail", args: { to: "buyer@example.com", subject: "Renewal" }, risk_level: "medium", run_id: "run-9" },
  policy: { source: "hitl_default", required_approvals: 1 },
}
const job = { jobId: "j-1", kind: "agent_run", status: "awaiting_approval", result: { action_title: "Draft the Q1 renewal plan" }, error: null, createdAt: "2026-12-10T08:00:00Z", finishedAt: null }
const event = { id: "e-1", source: "agent", event_type: "run_completed", title: "Invoices reconciled", body: "12 invoices matched", status: "completed", entity_type: null, entity_id: null, url: "https://gravitre.app/runs/r-1", integration: null, metadata: null, created_at: "2026-12-10T07:00:00Z" }
const conversation = { id: "c-1", title: "Invoices this week", preview: "Twelve.", updated_at: "2026-12-10T06:00:00Z", created_at: "2026-12-10T06:00:00Z", message_count: 2, surface: "mobile" }

async function fakeCore(page: Page, foreign: string[]) {
  page.on("request", (r) => {
    const u = new URL(r.url())
    if (u.origin !== API && u.origin !== APP && u.origin !== "http://localhost:1420" && !u.protocol.startsWith("data") && !u.protocol.startsWith("blob")) foreign.push(r.url())
  })
  await page.route(`${APP}/**`, (route) => route.fulfill({ status: 200, contentType: "application/json", body: "{}" }))
  await page.route(`${API}/**`, (route) => {
    const path = new URL(route.request().url()).pathname
    const json = (body: unknown) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) })
    if (path === "/api/auth/me") return json({ email: "owner@example.com", organizations: [{ id: "org-a", name: "Acme Holdings International" }, { id: "org-b", name: "Beta" }] })
    if (path === "/api/approvals") return json({ approvals: [approval] })
    if (path === "/api/agent-jobs") return json({ jobs: [job] })
    if (path === "/api/activity/recent") return json({ events: [event] })
    if (path === "/api/conversations") return json({ conversations: [conversation] })
    if (path === "/api/conversations/c-1/messages") return json({ messages: [{ id: "m1", role: "user", content: "How many invoices are open?", created_at: "" }, { id: "m2", role: "assistant", content: "Twelve, totalling $8,400.", created_at: "" }] })
    if (path === "/api/voice/status") return json({ tts_enabled: true, stt_enabled: true })
    if (path === "/api/org/role-permissions") return json({ my_role: "owner", my_capabilities: ["approve_writes"] })
    return json({})
  })
}

async function check(page: Page, label: string) {
  // Views fade in: let entrance animations finish, or axe measures text colour mid-fade.
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running" || a.effect?.getTiming().iterations === Infinity), undefined, { timeout: 5_000 })
  await page.addScriptTag({ path: axePath() })
  const violations = await page.evaluate(async (tags) => {
    const w = window as unknown as { axe: { run: (d: Document, o: unknown) => Promise<{ violations: Array<{ id: string; impact: string | null; nodes: Array<{ target: unknown[] }> }> }> } }
    const r = await w.axe.run(document, { runOnly: { type: "tag", values: tags }, resultTypes: ["violations"] })
    return r.violations.map((v) => ({ id: v.id, impact: v.impact, targets: v.nodes.slice(0, 4).map((n) => n.target.join(" ")) }))
  }, TAGS)
  test.info().annotations.push({ type: `axe ${label}`, description: JSON.stringify(violations) })
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical")
  expect(serious, `${label}: ${JSON.stringify(serious, null, 2)}`).toEqual([])
  const cut = await page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>("body *")]
      .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.right > window.innerWidth + 0.5 })
      .map((e) => `${e.tagName.toLowerCase()}.${String(e.className)} "${(e.textContent || "").trim().slice(0, 30)}" right=${Math.round(e.getBoundingClientRect().right)}`),
  )
  expect(cut, `${label}: nothing past the window's right edge`).toEqual([])
}

test("every view fits the smallest window, is accessible and talks only to Gravitre", async ({ page }) => {
  const errors: string[] = []
  const foreign: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()) })
  await fakeCore(page, foreign)
  await page.goto("/e2e/harness.html")
  await expect(page.getByRole("heading", { name: "Ask anything" })).toBeVisible()
  // The dark projects really render the dark theme (the app follows the system setting).
  const dark = await page.locator(".g").first().evaluate((e) => e.classList.contains("dark"))
  expect(dark).toBe(test.info().project.use.colorScheme === "dark")
  await check(page, "Home")

  // A view with work waiting adds its count to the name ("Approvals 1").
  const nav = (name: string) => page.locator("nav").getByRole("button", { name: new RegExp(`^${name}\\b`) }).first()
  for (const [name, shows] of [
    ["Ask", "Invoices this week"],
    ["Assignments", "Draft the Q1 renewal plan"],
    ["Approvals", "Send renewal email"],
    ["Activity", "Invoices reconciled"],
  ] as const) {
    await nav(name).click()
    await expect(page.getByText(shows).first()).toBeVisible()
    await check(page, name)
  }
  await nav("Voice").click()
  await expect(page.locator("main, [role=main]").first()).toBeVisible()
  await check(page, "Voice")

  expect(errors, "no script errors").toEqual([])
  expect(foreign, "no request outside Gravitre").toEqual([])
})

test("detail views, forms and the command bar fit the smallest window and are accessible", async ({ page }) => {
  const errors: string[] = []
  const foreign: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()) })
  await fakeCore(page, foreign)
  await page.goto("/e2e/harness.html")
  await expect(page.getByRole("heading", { name: "Ask anything" })).toBeVisible()
  const nav = (name: string) => page.locator("nav").getByRole("button", { name: new RegExp(`^${name}\\b`) }).first()

  await nav("Approvals").click()
  const approvalDetail = page.getByRole("region", { name: "Approval detail" })
  await expect(approvalDetail.getByRole("heading", { name: "Send renewal email" })).toBeVisible()
  await check(page, "Approval detail")
  await approvalDetail.getByRole("button", { name: /^Reject/ }).click()
  await expect(approvalDetail.locator("textarea")).toBeVisible()
  await check(page, "Approval reject form")

  await nav("Assignments").click()
  await page.getByText("Draft the Q1 renewal plan").first().click()
  await expect(page.getByRole("heading", { name: "Draft the Q1 renewal plan" })).toBeVisible()
  await check(page, "Assignment detail")

  await nav("Activity").click()
  await page.getByRole("button", { name: /Invoices reconciled/ }).first().click()
  await expect(page.getByRole("button", { name: "Close details" })).toBeVisible()
  await check(page, "Activity detail")

  await nav("Ask").click()
  await page.getByRole("button", { name: /Invoices this week/ }).first().click()
  await expect(page.getByText("Twelve, totalling $8,400.")).toBeVisible()
  await check(page, "Open conversation")

  await page.keyboard.press("ControlOrMeta+k")
  await expect(page.getByRole("dialog").first()).toBeVisible()
  await check(page, "Command bar")

  expect(errors, "no script errors").toEqual([])
  expect(foreign, "no request outside Gravitre").toEqual([])
})

test("keyboard: every view can be tabbed through, focus is always visible, and Tab never gets stuck", async ({ page }) => {
  await fakeCore(page, [])
  await page.goto("/e2e/harness.html")
  await expect(page.getByRole("heading", { name: "Ask anything" })).toBeVisible()
  for (const view of ["Home", "Ask", "Assignments", "Approvals", "Activity", "Voice"]) {
    if (view !== "Home") await page.locator("nav").getByRole("button", { name: new RegExp(`^${view}\\b`) }).first().click()
    await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running" || a.effect?.getTiming().iterations === Infinity), undefined, { timeout: 5_000 })
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur())
    const stops: string[] = []
    const problems: string[] = []
    let wrapped = false
    for (let i = 0; i < 80 && !wrapped; i++) {
      await page.keyboard.press("Tab")
      const stop = await page.evaluate(() => {
        const e = document.activeElement as HTMLElement | null
        if (!e || e === document.body) return null
        const shows = (el: Element) => { const cs = getComputedStyle(el); return (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0) || cs.boxShadow !== "none" }
        // A text field may draw its focus ring on its container (.composer, .field).
        const box = e.closest(".composer, .field")
        const r = e.getBoundingClientRect()
        return {
          id: `${e.tagName.toLowerCase()}[${(e.getAttribute("aria-label") || e.textContent || "").trim().slice(0, 24)}]#${[...document.querySelectorAll("*")].indexOf(e)}`,
          ring: shows(e) || (box !== null && shows(box)),
          onScreen: r.width > 0 && r.height > 0 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth,
        }
      })
      if (!stop) { stops.push("(page)"); continue }
      if (stops.includes(stop.id)) { wrapped = true; break }
      stops.push(stop.id)
      if (!stop.ring) problems.push(`no visible focus: ${stop.id}`)
      if (!stop.onScreen) problems.push(`focus off screen: ${stop.id}`)
    }
    expect(wrapped, `${view}: Tab comes back round instead of getting stuck (${stops.length} stops)`).toBe(true)
    expect(stops.length, `${view}: has keyboard stops`).toBeGreaterThan(3)
    expect(problems, `${view}`).toEqual([])
  }
})

test("offline: the window says so, an approval made offline is not sent and stays waiting, and it goes through once back online", async ({ page, context }) => {
  const errors: string[] = []
  const foreign: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  await fakeCore(page, foreign)
  const approves: string[] = []
  await page.route(`${API}/api/approvals/*/approve`, (route) => {
    approves.push(route.request().url())
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: "approved", execution_status: "completed" }) })
  })
  await page.goto("/e2e/harness.html")
  await expect(page.getByRole("heading", { name: "Ask anything" })).toBeVisible()
  await expect(page.getByText("Synced", { exact: true }).first()).toBeVisible()
  const nav = page.locator("nav").getByRole("button", { name: /^Approvals\b/ }).first()
  await nav.click()
  await expect(page.getByText("Send renewal email").first()).toBeVisible()

  await context.setOffline(true)
  await expect(page.getByText("Offline", { exact: true }).first()).toBeVisible()
  await page.getByRole("button", { name: /^Approve\b/ }).click()
  // The undo window (4 s) runs first; only then does the app decide whether to send.
  await expect(page.getByText(/You're offline, so the approval for Send renewal email wasn't sent\. It's still waiting for you\./)).toBeVisible({ timeout: 8_000 })
  expect(approves, "nothing is sent while offline").toEqual([])
  await expect(page.getByText("Send renewal email").first()).toBeVisible()
  await check(page, "Approvals offline")

  await context.setOffline(false)
  await expect(page.getByText("Synced", { exact: true }).first()).toBeVisible()
  await page.getByRole("button", { name: /^Approve\b/ }).click()
  await expect.poll(() => approves.length, { timeout: 8_000 }).toBe(1)
  expect(errors, "no script errors").toEqual([])
  expect(foreign, "no request outside Gravitre").toEqual([])
})

test("reduced motion: nothing keeps moving on any view", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" })
  await fakeCore(page, [])
  await page.goto("/e2e/harness.html")
  await expect(page.getByRole("heading", { name: "Ask anything" })).toBeVisible()
  const moving = () => page.evaluate(() => document.getAnimations()
    .filter((a) => a.playState === "running" && a.effect?.getTiming().iterations === Infinity)
    .map((a) => { const t = (a.effect as KeyframeEffect | null)?.target as Element | null; return `${(a as CSSAnimation).animationName ?? "?"} on ${t?.tagName.toLowerCase()}.${t?.className}` }))
  for (const name of ["Home", "Ask", "Assignments", "Approvals", "Activity", "Voice"]) {
    if (name !== "Home") await page.locator("nav").getByRole("button", { name: new RegExp(`^${name}\\b`) }).first().click()
    await page.waitForTimeout(400)
    expect(await moving(), `${name}: no endless animation with reduced motion`).toEqual([])
  }
})

/**
 * App zoom (founder decision 2026-12-10: the desktop app offers its own zoom). The webview's zoom
 * scales CSS px, so at zoom z the smallest window (960 × 640) lays out like a (960/z) × (640/z) page.
 * These checks render each view at that size: nothing is cut off past the right or bottom edge
 * unless it sits in something that scrolls, and the rail can still reach every view.
 */
async function reachable(page: Page, label: string) {
  const cut = await page.evaluate(() => {
    const scrolls = (el: Element | null): boolean => {
      for (let p = el?.parentElement ?? null; p; p = p.parentElement) {
        const cs = getComputedStyle(p)
        if (/(auto|scroll)/.test(cs.overflowY) && p.scrollHeight > p.clientHeight) return true
      }
      return false
    }
    return [...document.querySelectorAll<HTMLElement>("body *")]
      .filter((e) => {
        const r = e.getBoundingClientRect()
        if (r.width === 0 || r.height === 0 || getComputedStyle(e).visibility === "hidden") return false
        if (e.closest("[aria-hidden=true]")) return false
        return (r.bottom > window.innerHeight + 0.5 && !scrolls(e)) || r.right > window.innerWidth + 0.5
      })
      .filter((e, _i, all) => !all.some((o) => o !== e && o.contains(e)))
      .map((e) => `${e.tagName.toLowerCase()}.${String(e.className).slice(0, 40)} "${(e.textContent || "").trim().slice(0, 30)}" r=${Math.round(e.getBoundingClientRect().right)} b=${Math.round(e.getBoundingClientRect().bottom)}`)
  })
  expect.soft(cut, `${label}: nothing cut off at ${page.viewportSize()?.width}×${page.viewportSize()?.height}`).toEqual([])
  // Every control that is on screen can be clicked where it is drawn: nothing covers it and no
  // box clips it (a control scrolled out of its list is skipped; scrolling brings it back).
  const blocked = await page.evaluate(() => {
    // An open dialog, or the context panel opened over the conversation, is what can be used.
    const drawer = [...document.querySelectorAll<HTMLElement>(".ctx")].find((e) => getComputedStyle(e).position === "absolute")
    const scope = document.querySelector("[role=dialog]") ?? drawer ?? document.body
    const out: string[] = []
    for (const e of scope.querySelectorAll<HTMLElement>("button, a[href], input, textarea, select, [role=button], [role=radio], [tabindex='0']")) {
      const r = e.getBoundingClientRect()
      if (r.width === 0 || r.height === 0 || getComputedStyle(e).visibility === "hidden" || e.closest("[aria-hidden=true], .sr")) continue
      let x = r.left + r.width / 2
      let y = r.top + r.height / 2
      let skip = x < 0 || y < 0 || x > innerWidth || y > innerHeight
      for (let p = e.parentElement; p && !skip; p = p.parentElement) {
        const cs = getComputedStyle(p)
        if (cs.overflowX === "visible" && cs.overflowY === "visible") continue
        const pr = p.getBoundingClientRect()
        const scrolls = /(auto|scroll)/.test(cs.overflowY + cs.overflowX)
        const inside = x >= pr.left && x <= pr.right && y >= pr.top && y <= pr.bottom
        if (!inside && scrolls) skip = true
        else if (!inside) { out.push(`clipped: ${e.tagName.toLowerCase()} "${(e.getAttribute("aria-label") || e.textContent || "").trim().slice(0, 30)}"`); skip = true }
        else { x = Math.min(Math.max(x, pr.left + 1), pr.right - 1); y = Math.min(Math.max(y, pr.top + 1), pr.bottom - 1) }
      }
      if (skip) continue
      const top = document.elementFromPoint(x, y)
      if (top && top !== e && !e.contains(top) && !top.contains(e)) out.push(`covered: ${e.tagName.toLowerCase()} "${(e.getAttribute("aria-label") || e.textContent || "").trim().slice(0, 30)}" by ${top.tagName.toLowerCase()}.${String(top.className).slice(0, 30)}`)
    }
    return [...new Set(out)]
  })
  expect.soft(blocked, `${label}: every control on screen can be clicked`).toEqual([])
}

for (const z of [1.25, 1.5, 2]) {
  test(`app zoom ${z * 100}%: every view still fits the smallest window and can be reached`, async ({ page }) => {
    const errors: string[] = []
    page.on("pageerror", (e) => errors.push(e.message))
    await page.setViewportSize({ width: Math.floor(960 / z), height: Math.floor(640 / z) })
    await fakeCore(page, [])
    await page.goto("/e2e/harness.html")
    await expect(page.getByRole("heading", { name: "Ask anything" })).toBeVisible()
    await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running" || a.effect?.getTiming().iterations === Infinity), undefined, { timeout: 5_000 })
    await reachable(page, "Home")
    const nav = (name: string) => page.locator("nav").getByRole("button", { name: new RegExp(`^${name}\\b`) }).first()
    for (const name of ["Ask", "Assignments", "Approvals", "Activity", "Voice", "Settings"]) {
      if (name === "Settings") await page.keyboard.press("ControlOrMeta+,")
      else await nav(name).click()
      await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running" || a.effect?.getTiming().iterations === Infinity), undefined, { timeout: 5_000 })
      await reachable(page, name)
    }
    // Open details, forms and the command bar too.
    const settle = () => page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running" || a.effect?.getTiming().iterations === Infinity), undefined, { timeout: 5_000 })
    await nav("Approvals").click()
    const approvalDetail = page.getByRole("region", { name: "Approval detail" })
    await approvalDetail.getByRole("button", { name: /^Reject/ }).click()
    await expect(approvalDetail.locator("textarea")).toBeAttached()
    await settle()
    await reachable(page, "Approval reject form")
    await nav("Assignments").click()
    await page.getByText("Draft the Q1 renewal plan").first().click()
    await settle()
    await reachable(page, "Assignment detail")
    await nav("Activity").click()
    await page.getByRole("button", { name: /Invoices reconciled/ }).first().click()
    await expect(page.getByRole("button", { name: "Close details" })).toBeAttached()
    await settle()
    await reachable(page, "Activity detail")
    await nav("Ask").click()
    await page.getByRole("button", { name: /Invoices this week/ }).first().click()
    await expect(page.getByText("Twelve, totalling $8,400.")).toBeAttached()
    await settle()
    await reachable(page, "Open conversation")
    // The context panel starts closed here; opened, it can be closed again from inside it.
    await expect(page.getByRole("complementary", { name: "Context" })).toHaveCount(0)
    await page.getByRole("button", { name: "Show context" }).click()
    await settle()
    await reachable(page, "Context panel")
    await page.getByRole("button", { name: "Close context" }).click()
    await expect(page.getByRole("complementary", { name: "Context" })).toHaveCount(0)
    await page.keyboard.press("ControlOrMeta+k")
    await expect(page.getByRole("dialog").first()).toBeVisible()
    await settle()
    await reachable(page, "Command bar")
    expect(errors, "no script errors").toEqual([])
  })
}

test("app zoom keys: Ctrl/Cmd + and − step the zoom, Ctrl/Cmd 0 resets it, Settings shows it, and it is remembered", async ({ page }) => {
  await fakeCore(page, [])
  await page.goto("/e2e/harness.html")
  await expect(page.getByRole("heading", { name: "Ask anything" })).toBeVisible()
  const zoom = () => page.evaluate(() => getComputedStyle(document.documentElement).zoom)
  await expect.poll(zoom).toBe("1")
  await page.keyboard.press("ControlOrMeta+=")
  await expect.poll(zoom).toBe("1.1")
  await page.keyboard.press("ControlOrMeta+Shift+=") // "+" on a US keyboard
  await expect.poll(zoom).toBe("1.25")
  await expect(page.getByRole("status").filter({ hasText: "Zoom 125%" }).first()).toBeAttached()
  await page.keyboard.press("ControlOrMeta+-")
  await expect.poll(zoom).toBe("1.1")
  for (let i = 0; i < 12; i++) await page.keyboard.press("ControlOrMeta+=")
  await expect.poll(zoom).toBe("2") // stops at 200%
  await page.keyboard.press("ControlOrMeta+,")
  const row = page.getByRole("group", { name: "Zoom" })
  await expect(row.getByText("200%")).toBeVisible()
  await expect(row.getByRole("button", { name: "Zoom in" })).toBeDisabled()
  await page.reload()
  await expect(page.getByRole("heading").first()).toBeVisible()
  await expect.poll(zoom, "remembered on this computer").toBe("2")
  await page.keyboard.press("ControlOrMeta+0")
  await expect.poll(zoom).toBe("1")
  for (let i = 0; i < 6; i++) await page.keyboard.press("ControlOrMeta+-")
  await expect.poll(zoom).toBe("0.8") // stops at 80%
})
