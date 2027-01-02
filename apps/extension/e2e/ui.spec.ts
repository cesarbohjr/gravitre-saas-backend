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
let answers: Array<{ status?: number; body?: unknown; drop?: boolean; wait?: Promise<void> }> = []
let more: Record<string, unknown> = {}
test.beforeEach(() => {
  briefing = { briefing: SAMPLE, latest_sweep: { id: "s1", status: "partial", created_at: "2027-01-01T08:02:00Z" }, readiness: { connector_count: 6 } }
  asked = []
  answers = []
  more = {}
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
      const next = answers.shift()
      if (!next) return json({ answer: "Start with the tickets.", conversationId: "c1" })
      return (next.wait ?? Promise.resolve()).then(() => (next.drop ? route.abort("internetdisconnected") : route.fulfill({ status: next.status ?? 200, contentType: "application/json", body: JSON.stringify(next.body) })))
    }
    if (path in more) return json(more[path])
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

/** Everything Chat in the side panel could do before its redesign, still here and still working. */
const ANSWER = {
  answer: "You're on track. SLA breaches are down **14%**.\n\n- 41 so far, see [the report](https://example.com/r)\n- Most are `P2`\n\n<img src=x onerror=alert(1)>",
  conversationId: "c1",
  contextSources: { usedCount: 2, used: [{ name: "SLA tickets", kind: "Zendesk", texts: ["41 tickets."] }, { name: "Support team", kind: "Memory" }], skipped: [{ label: "HubSpot", count: 2 }] },
}
const shot = (page: Page, name: string) => (process.env.CHAT_SHOTS ? page.screenshot({ path: join(process.env.CHAT_SHOTS, `${name}-${test.info().project.name}.png`) }) : null)

async function openChat(page: Page, { onPage = false } = {}) {
  more["/api/agents"] = { agents: [{ id: "a1", name: "Inbound Lead Triage", role: "Sales", department: "Sales" }, { id: "a2", name: "Ticket Helper", department: "Support" }] }
  more["/api/extension/workflows"] = { workflows: [{ id: "w1", name: "Lead follow-up", progressSteps: [{ label: "Draft the email", action: "gmail.messages.draft" }] }] }
  more["/api/org/role-permissions"] = { my_role: "owner", my_capabilities: ["approve_writes"] }
  more["/api/extension/workflows/execute"] = { confirmationToken: "tok-1", workflowName: "Lead follow-up", progressSteps: [{ label: "Draft the email", action: "gmail.messages.draft" }] }
  await page.setViewportSize({ width: 400, height: 800 })
  await page.addInitScript(({ onPage }) => {
    const w = window as unknown as { chrome: { tabs: Record<string, unknown> }; listened: number; SpeechRecognition: unknown }
    w.listened = 0
    w.SpeechRecognition = class { start() { w.listened++ } abort() {} }
    document.addEventListener("DOMContentLoaded", () => {
      if (!onPage) w.chrome.tabs.query = async () => [{ id: 1, url: "https://example.com/", title: "Example" }]
      w.chrome.tabs.sendMessage = (_id: number, m: { type: string }, cb: (v: unknown) => void) => cb(m.type === "GV_SELECTION" ? { ok: true, text: "Dana runs support." } : { ok: true, kind: "people", context: { fullName: "Dana Reyes", company: "Northwind", title: "COO" }, text: "Dana Reyes, COO" })
    })
  }, { onPage })
  const errors: string[] = []
  await open(page, "sidepanel.html", "signed-in", [], errors, "owner")
  return errors
}
const ask = async (page: Page, text: string) => {
  await page.getByLabel("Message").fill(text)
  await page.getByLabel("Message").press("Enter")
}

test("an answer without a record of sources lists what its searches found", async ({ page }) => {
  const errors = await openChat(page)
  answers.push({ wait: Promise.resolve(), body: { answer: "Pro is $40.", conversationId: "c1", contextSources: null, searches: [{ results: [{ title: "Price list", url: "https://example.com/prices", snippet: "Pro is $40 a month." }, { title: "Team notes", sourceId: "s1" }] }] } })
  await ask(page, "What does Pro cost?")
  await page.getByText("1 source · 1 also used").click()
  await page.getByText("Price list · Web").click()
  await expect(page.getByText("Pro is $40 a month.")).toBeVisible()
  await expect(page.getByRole("link", { name: "Open page" })).toHaveAttribute("href", "https://example.com/prices")
  await expect(page.getByText("Team notes · Your knowledge")).toBeVisible()
  expect(errors).toEqual([])
})

test("chat in the side panel: start, work, answer and approval", async ({ page }) => {
  const errors = await openChat(page)
  await expect(page.getByRole("heading", { name: "What can I do for you?" })).toBeVisible()
  for (const name of ["New conversation", "More", "Choose an agent", "Commands", "Talk", "Send", "1 approval waiting", "Lead follow-up", "Continue on web ↗"]) await expect(page.getByRole("button", { name, exact: true })).toBeVisible()
  await shot(page, "start")
  await check(page, "chat start")
  await keyboard(page, "chat start")

  let finish = () => {}
  answers.push({ wait: new Promise<void>((r) => (finish = r)), body: ANSWER })
  await ask(page, "How are breaches?")
  await expect(page.getByRole("status", { name: "Thinking…" })).toBeVisible()
  await shot(page, "working")
  finish()
  await expect(page.locator(".gc-a b")).toHaveText("14%")
  await expect(page.locator(".gc-a li")).toHaveCount(2)
  await expect(page.getByRole("link", { name: "the report" })).toHaveAttribute("href", "https://example.com/r")
  await expect(page.locator(".gc-a img"), "words stay words").toHaveCount(0)
  await expect(page.getByText("Inbound Lead Triage · Sales")).toBeVisible()
  await shot(page, "answer")
  await page.getByText("1 source · 1 also used · 2 left out").click()
  await page.getByText("SLA tickets · Zendesk").click()
  await expect(page.getByText("41 tickets.")).toBeVisible()
  for (const name of ["Copy", "Ask again", "Read aloud"]) await expect(page.getByRole("button", { name, exact: true })).toBeVisible()
  await shot(page, "sources")
  await check(page, "chat answer")

  await page.getByRole("button", { name: "New conversation" }).click()
  await page.getByRole("button", { name: "Lead follow-up" }).click()
  await expect(page.getByText("Needs approval")).toBeVisible()
  await shot(page, "approval")
  await check(page, "chat approval")
  await page.getByRole("button", { name: "Cancel" }).click()
  await expect(page.getByText("Cancelled. Nothing ran.")).toBeVisible()

  answers.push({ status: 500, body: { detail: "HubSpot stopped responding" } })
  await ask(page, "Update the dates")
  await expect(page.getByRole("alert")).toContainText("Not confirmed. HubSpot stopped responding. Check this conversation and Approvals before asking again.")
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0)
  await shot(page, "failed")
  await check(page, "chat failed")
  expect(errors).toEqual([])
})

test("chat: asking again is offered only when Gravitre turned the message away", async ({ page }) => {
  await openChat(page)
  answers.push({ status: 429, body: { detail: "Too many requests" } }, { drop: true })
  await ask(page, "Update the dates")
  await expect(page.getByRole("alert")).toContainText("This wasn't sent.")
  await page.getByRole("button", { name: "Try again" }).click()
  await expect(page.getByRole("alert")).toContainText("Your message may have arrived.")
  await expect(page.locator(".gc-u")).toHaveCount(1)
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0)
  expect(asked).toHaveLength(2)
  // Core also answers 400 when a turn fails partway through.
  answers.push({ status: 400, body: { detail: "Something was wrong with that" } })
  await ask(page, "Update them")
  await expect(page.getByRole("alert").last()).toContainText("Check this conversation and Approvals before asking again.")
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0)
})

test("chat: a plan staged by the answer is approved in the chat", async ({ page }) => {
  await openChat(page)
  more["/api/approvals"] = { approvals: [] }
  answers.push({ body: { answer: "I drafted it.", conversationId: "c1", pendingTask: { title: "Send 6 emails", steps: ["Send the reminder"] } } })
  const decided: string[] = []
  await page.route(`${API}/api/approvals**`, (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ approvals: [{ ...approval, viewer_can_approve: true, context: { ...approval.context, conversation_id: "c1" } }] }) }))
  await page.route(`${API}/api/approvals/*/approve`, (route) => { decided.push(route.request().url()); return route.fulfill({ status: 200, contentType: "application/json", body: "{}" }) })
  await ask(page, "Remind them")
  await expect(page.getByRole("button", { name: "Edit" })).toBeVisible()
  await page.getByRole("button", { name: "Approve plan" }).click()
  await expect(page.getByText("Approved. The plan is running.")).toBeVisible()
  expect(decided).toHaveLength(1)
})

test("chat: the open page, a selection, commands, agents and voice", async ({ page }) => {
  const errors = await openChat(page, { onPage: true })
  await expect(page.getByText("Page context · Person")).toBeVisible()
  await expect(page.getByText("Suggested for this page")).toBeVisible()
  await shot(page, "page")
  await check(page, "chat on a page")
  await page.getByRole("button", { name: "Commands" }).click()
  await expect(page.getByRole("menuitem", { name: "Summarize page" })).toBeVisible()
  await shot(page, "commands")
  await page.keyboard.press("Escape")
  await page.getByLabel("Message").fill("@")
  await page.getByRole("menuitem", { name: /Ticket Helper/ }).click()
  await expect(page.getByLabel("Message")).toHaveAttribute("placeholder", "Ask Ticket Helper anything")
  await page.getByRole("button", { name: "Selection" }).click()
  await expect(page.getByRole("button", { name: "Selection" })).toHaveAttribute("aria-pressed", "true")
  await ask(page, "Who is this?")
  await expect(page.getByText("Start with the tickets.")).toBeVisible()
  expect(asked[0]).toMatchObject({ agentId: "a2", pageContext: { fullName: "Dana Reyes", selection: "Dana runs support." } })
  await page.getByRole("button", { name: "Stop", exact: true }).click()
  await expect(page.getByText(/^Not using this page/)).toBeVisible()
  await page.getByRole("button", { name: "Use page" }).click()
  await page.getByRole("button", { name: "Talk", exact: true }).click()
  expect(await page.evaluate(() => (window as unknown as { listened: number }).listened)).toBe(1)
  await expect(page.locator(".orb")).toBeVisible()
  await expect(page.locator(".sp-chat")).toHaveCount(0)
  await shot(page, "voice")
  await page.getByRole("button", { name: "Switch to text", exact: true }).click()
  await expect(page.getByText("Start with the tickets.")).toBeVisible()
  expect(errors).toEqual([])
})
