import { existsSync, readFileSync, realpathSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { expect, test, type Page } from "@playwright/test"

/**
 * The popup (340 px) and side panel (400 px) as people see them: the real popup.js / sidepanel.js
 * talking to the real background.js, with chrome.* replaced by an in-page stand-in and Gravitre's
 * API answered by the spec. Checks: axe WCAG 2.2 A/AA (no serious or critical finding), nothing past
 * the right edge, keyboard focus always visible and never trapped, no script errors, and no request
 * anywhere but this page, Gravitre's API and gravitre.app.
 */
const HERE = dirname(fileURLToPath(import.meta.url))
const API = "https://gravitre-saas-backend-production.up.railway.app"
const APP = "https://gravitre.app"
const BACKGROUND = readFileSync(join(HERE, "..", "background.js"), "utf8")

function axePath(): string {
  const sibling = (dir: string, name: string) => realpathSync(join(realpathSync(dir), "..", name))
  const next = join(HERE, "..", "..", "web", "node_modules", "eslint-config-next")
  const file = join(sibling(sibling(next, "eslint-plugin-jsx-a11y"), "axe-core"), "axe.min.js")
  if (!existsSync(file)) throw new Error(`axe-core not found at ${file}`)
  return file
}
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]

type State = "signed-in" | "signed-out" | "offline"
const SIGNED_IN = { accessToken: "tok", refreshToken: "ref", orgId: "org_a", apiBase: API, appBase: APP, gvConsent: { at: 1 } }

/** chrome.* for one page; the background's listeners run in the same page. */
function standIn(stored: Record<string, unknown>) {
  const store: Record<string, unknown> = JSON.parse(JSON.stringify(stored))
  const listeners: Array<(m: unknown, s: unknown, r: (v: unknown) => void) => unknown> = []
  const ev = () => ({ addListener: () => {}, removeListener: () => {}, hasListener: () => false })
  const pick = (keys: unknown) => {
    if (keys == null) return { ...store }
    const list = Array.isArray(keys) ? keys : typeof keys === "string" ? [keys] : Object.keys(keys as object)
    return Object.fromEntries(list.filter((k) => k in store).map((k) => [k, store[k]]))
  }
  const tab = { id: 1, windowId: 1, url: "https://www.linkedin.com/in/dana-reyes", title: "Dana Reyes | LinkedIn", active: true }
  ;(window as unknown as { chrome: unknown }).chrome = {
    runtime: {
      id: "extid",
      lastError: undefined,
      getURL: (p: string) => `${location.origin}/${p}`,
      getManifest: () => ({ version: "test", name: "Gravitre" }),
      onInstalled: ev(), onStartup: ev(), onMessageExternal: ev(),
      onMessage: { addListener: (fn: (typeof listeners)[number]) => listeners.push(fn) },
      sendMessage: (message: unknown, cb?: (v: unknown) => void) => {
        const sender = { id: "extid", url: location.href }
        let answered = false
        const reply = (v: unknown) => { if (!answered) { answered = true; cb?.(v) } }
        for (const fn of listeners) if (fn(message, sender, reply)) return
        reply(undefined)
      },
    },
    storage: {
      local: {
        get: async (keys: unknown) => pick(keys),
        set: async (v: Record<string, unknown>) => { Object.assign(store, v) },
        remove: async (k: string | string[]) => { for (const x of Array.isArray(k) ? k : [k]) delete store[x] },
      },
      onChanged: ev(),
    },
    tabs: {
      query: async () => [tab],
      get: async () => tab,
      create: async () => ({}),
      sendMessage: (_id: number, _m: unknown, cb?: (v: unknown) => void) => { cb?.(undefined) },
      onActivated: ev(), onUpdated: ev(),
    },
    alarms: { create: () => {}, onAlarm: ev() },
    commands: { onCommand: ev() },
    action: { setBadgeText: async () => {}, setBadgeBackgroundColor: async () => {}, setTitle: async () => {} },
    sidePanel: { open: async () => {}, setPanelBehavior: async () => {} },
    scripting: { executeScript: async () => [], insertCSS: async () => {} },
    permissions: { contains: async () => false, request: async () => false, onAdded: ev(), onRemoved: ev() },
  }
}

const approval = { id: "apr_1", title: "Update the deal stage to Proposal", status: "pending", type: "connector_write", created_at: "2026-12-10T09:00:00Z", context: { integration: "salesforce", label: "Update opportunity", args: { StageName: "Proposal" }, risk_level: "medium" } }

const SAMPLE = JSON.parse(readFileSync(join(HERE, "..", "..", "web", "__tests__", "briefing", "sample.json"), "utf8")) as Record<string, unknown>
let briefing: Record<string, unknown> = {}
let asked: Record<string, unknown>[] = []
test.beforeEach(() => {
  briefing = { briefing: SAMPLE, latest_sweep: { id: "s1", status: "partial", created_at: "2027-01-01T08:02:00Z" }, readiness: { connector_count: 6 } }
  asked = []
})

async function open(page: Page, file: "popup.html" | "sidepanel.html", state: State, foreign: string[], errors: string[], role?: "owner" | "member") {
  page.on("pageerror", (e) => errors.push(e.message))
  page.on("request", (r) => {
    const u = new URL(r.url())
    if (u.origin !== "http://localhost:1440" && u.origin !== API && u.origin !== APP && u.protocol !== "data:" && u.protocol !== "blob:") foreign.push(r.url())
  })
  await page.route(`${APP}/**`, (route) => route.fulfill({ status: 404, body: "" }))
  await page.route(`${API}/**`, (route) => {
    if (state === "offline") return route.abort("internetdisconnected")
    const path = new URL(route.request().url()).pathname
    const json = (body: unknown) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) })
    if (path === "/api/auth/me") return json({ email: "owner@example.com", user: { full_name: "Owner" }, organizations: [{ id: "org_a", name: "Acme Holdings International", role: role ?? "owner" }, { id: "org_b", name: "Beta" }] })
    if (path === "/api/extension/session") return json({ connectedIntegrations: ["salesforce", "gmail"], orgId: "org_a" })
    if (path === "/api/approvals") return json({ approvals: [approval] })
    if (path === "/api/conversations") return json({ conversations: [] })
    if (path === "/api/intelligence/overview") return json(briefing)
    if (path === "/api/intelligence/overview/sweeps") {
      briefing.latest_sweep = { id: "s2", status: "running", created_at: "2027-01-02T08:00:00Z", results: { progress: { reading: "HubSpot", done: 0, total: 1, apps: [{ app: "hubspot", label: "HubSpot" }] } } }
      return json({ sweep: briefing.latest_sweep, started: true, message: "" })
    }
    if (path === "/api/extension/chat") {
      asked.push(route.request().postDataJSON() as Record<string, unknown>)
      return json({ answer: "Start with the tickets.", conversationId: "c1" })
    }
    return json({})
  })
  // Given a role, the person has been past the first-run step; without one the panel opens on it.
  const stored = state === "signed-out" ? { gvConsent: { at: 1 } } : role ? { ...SIGNED_IN, gvPrefs: { consentAt: 1 } } : SIGNED_IN
  const snapshot = { profile: { email: "owner@example.com", name: "Owner", orgName: "Acme Holdings International", organizations: [] }, connected: ["salesforce"], at: Date.now() - 60_000 }
  await page.addInitScript(standIn, state === "offline" ? { ...stored, snapshot } : stored)
  await page.addInitScript({ content: BACKGROUND })
  await page.goto(`/${file}`)
  await page.waitForLoadState("networkidle")
}

/** `row` scrolls sideways on purpose, as the design has it; what is inside may run past the edge. */
async function check(page: Page, label: string, row = "none") {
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
  const cut = await page.evaluate((row) =>
    [...document.querySelectorAll<HTMLElement>("body *")]
      .filter((e) => !e.parentElement?.closest(row))
      .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.right > document.documentElement.clientWidth + 0.5 })
      .map((e) => `${e.tagName.toLowerCase()}.${String(e.className)} "${(e.textContent || "").trim().slice(0, 30)}"`),
  row)
  expect(cut, `${label}: nothing past the right edge`).toEqual([])
}

async function keyboard(page: Page, label: string) {
  const seen: string[] = []
  for (let i = 0; i < 120; i++) {
    await page.keyboard.press("Tab")
    await page.waitForFunction(() => (document.activeElement?.getAnimations?.() ?? []).every((a) => a.playState !== "running"), undefined, { timeout: 2_000 }).catch(() => {})
    const f = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null
      if (!el || el === document.body) return null
      const ring = (e: Element | null) => {
        if (!e) return false
        const s = getComputedStyle(e)
        return (s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0) || (s.boxShadow !== "none" && s.boxShadow !== "")
      }
      const r = el.getBoundingClientRect()
      const id = `${el.tagName.toLowerCase()}|${el.getAttribute("aria-label") || (el.textContent || "").trim().slice(0, 24)}|${Math.round(r.top)}`
      return { id, visible: ring(el) || ring(el.parentElement), onScreen: r.width > 0 && r.height > 0 && r.right <= innerWidth + 1 && r.left >= -1 }
    })
    if (!f) {
      // Offline, the popup has nothing to act on (Ask and approving are paused): nothing to tab to is fine.
      const tabbable = await page.evaluate(() => [...document.querySelectorAll<HTMLElement>("a[href],button,input,select,textarea,[tabindex]")].filter((e) => !(e as HTMLButtonElement).disabled && e.tabIndex >= 0 && e.getClientRects().length > 0).length)
      if (tabbable === 0) return
      continue
    }
    expect(f.visible, `${label}: focus visible on ${f.id}`).toBe(true)
    expect(f.onScreen, `${label}: focused ${f.id} is on screen`).toBe(true)
    if (seen.includes(f.id)) return
    seen.push(f.id)
  }
  throw new Error(`${label}: Tab never came back round (${seen.length} stops)`)
}

for (const state of ["signed-in", "signed-out", "offline"] as const) {
  test(`popup, ${state}`, async ({ page }) => {
    await page.setViewportSize({ width: 340, height: 600 })
    const foreign: string[] = []
    const errors: string[] = []
    await open(page, "popup.html", state, foreign, errors)
    await expect(page.locator("#body")).not.toBeEmpty()
    if (state === "signed-in") await expect(page.getByRole("button", { name: "1 waiting for a decision" })).toBeVisible()
    if (state === "offline") await expect(page.getByText(/You're offline\. Showing what was saved/)).toBeVisible()
    await check(page, `popup ${state}`)
    await keyboard(page, `popup ${state}`)
    expect(errors, "no script errors").toEqual([])
    expect(foreign, "no request outside Gravitre").toEqual([])
  })

  test(`side panel, ${state}`, async ({ page }) => {
    await page.setViewportSize({ width: 400, height: 800 })
    const foreign: string[] = []
    const errors: string[] = []
    await open(page, "sidepanel.html", state, foreign, errors)
    await expect(page.locator("body")).not.toBeEmpty()
    await check(page, `side panel ${state}`)
    await keyboard(page, `side panel ${state}`)
    expect(errors, "no script errors").toEqual([])
    expect(foreign, "no request outside Gravitre").toEqual([])
  })
}

// WCAG 1.4.10 reflow: Chrome lets people narrow the side panel, and its page zoom shrinks the panel's
// CSS width further (a 640 px panel at 200% is 320 CSS px). At 320 CSS px nothing may need sideways
// scrolling or run past the edge, and every control must still be reachable by keyboard.
for (const state of ["signed-in", "signed-out", "offline"] as const) {
  test(`side panel at 320 CSS px, ${state}`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 })
    const foreign: string[] = []
    const errors: string[] = []
    await open(page, "sidepanel.html", state, foreign, errors)
    await expect(page.locator("body")).not.toBeEmpty()
    await check(page, `side panel 320 ${state}`)
    const { scrollWidth, clientWidth } = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth }))
    expect(scrollWidth, `side panel 320 ${state}: no sideways scrolling`).toBeLessThanOrEqual(clientWidth)
    await keyboard(page, `side panel 320 ${state}`)
    expect(errors, "no script errors").toEqual([])
    expect(foreign, "no request outside Gravitre").toEqual([])
  })
}

for (const width of [400, 320]) {
  test(`side panel briefing at ${width} CSS px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    const foreign: string[] = []
    const errors: string[] = []
    await open(page, "sidepanel.html", "signed-in", foreign, errors, "owner")
    await page.evaluate(() => { const w = window as unknown as { opened: string[]; chrome: { tabs: { create: (x: { url: string }) => Promise<object> } } }; w.opened = []; w.chrome.tabs.create = async ({ url }) => { w.opened.push(url); return {} } })
    await page.getByRole("tab", { name: "Briefing" }).click()
    await expect(page.getByText("4 things need your attention")).toBeVisible()
    await check(page, `side panel briefing ${width}`, ".bz-areas")
    await keyboard(page, `side panel briefing ${width}`)
    await page.getByRole("button", { name: "Make this a goal" }).first().click()
    await page.getByRole("button", { name: /^Sign in/ }).first().click()
    await expect.poll(() => page.evaluate(() => (window as unknown as { opened: string[] }).opened)).toEqual([
      `${APP}/intelligence/briefing?goal=zendesk%3Awaiting_tickets&ws=org_a&env=production`,
      `${APP}/connectors/c-fresh?ws=org_a&env=production`,
    ])
    await page.getByRole("button", { name: /^See the 14 tickets/ }).click()
    await expect(page.getByRole("dialog")).toBeVisible()
    await check(page, `side panel briefing records ${width}`, ".bz-areas")
    await page.keyboard.press("Escape")
    await page.getByLabel("Ask about this briefing").fill("Which one costs the most?")
    await page.getByRole("button", { name: "Read again" }).click()
    await expect(page.getByRole("button", { name: "Reading…" })).toBeDisabled()
    await expect(page.getByLabel("Ask about this briefing")).toHaveValue("Which one costs the most?")
    await page.getByLabel("Ask about this briefing").press("Enter")
    await expect(page.getByText("Start with the tickets.")).toBeVisible()
    expect(String(asked[0].message)).toContain("Which one costs the most?")
    expect(String(asked[0].message)).toContain("14 tickets")
    expect(JSON.stringify(asked[0]), "the open page is not sent with it").not.toContain("linkedin.com")
    expect(errors, "no script errors").toEqual([])
    expect(foreign, "no request outside Gravitre").toEqual([])
  })
}

test("the briefing is not offered to a member", async ({ page }) => {
  const errors: string[] = []
  await page.setViewportSize({ width: 400, height: 800 })
  await open(page, "sidepanel.html", "signed-in", [], errors, "member")
  await expect(page.getByRole("tab", { name: "Approvals" })).toBeVisible()
  await expect(page.getByRole("tab", { name: "Briefing" })).toHaveCount(0)
  expect(errors).toEqual([])
})
