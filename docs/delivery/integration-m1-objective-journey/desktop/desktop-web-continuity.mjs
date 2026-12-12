// Desktop -> Web workspace continuity on the DISPOSABLE stack, with a locally built QA desktop package.
//
// The QA app (app.gravitre.desktop.qa, scheme gravitre-qa) is built from development with
//   VITE_GRAVITRE_QA_APP_BASE=https://qa-web.gravitre.app  VITE_GRAVITRE_QA_API_BASE=https://qa-api.gravitre.app
// Both hostnames resolve to loopback in this container only (/etc/hosts) and are served over a disposable
// local CA by a TLS front to the local web (:3000) and backend (:8000). Nothing reaches a real host.
//
// Steps: desktop "Sign in with your browser" -> browser (signed in, workspace W1) opens /desktop/connect and
// authorizes -> gravitre-qa://auth link delivered to the running app (second launch, single-instance) ->
// desktop redeems the handoff and shows W1 -> desktop "Open Gravitre" opens the web app tagged ws=W1 ->
// the browser in W1 shows no mismatch; the browser in W2 is told and offered W1; a link tagged with a workspace
// the person isn't in offers no switch.
import fs from "node:fs"
import { spawn } from "node:child_process"
import { randomUUID } from "node:crypto"
import { chromium } from "@playwright/test"

const env = (k) => {
  const v = process.env[k]
  if (!v) throw new Error(`missing ${k}`)
  return v
}
const APP = env("QA_APP_BINARY")
const LOCAL = JSON.parse(fs.readFileSync(env("MSP_LOCAL_CONFIG"), "utf-8"))
const OPENED = env("OPENED_URLS_LOG")
const OUT = env("EVIDENCE_OUT")
const SHOTS = process.env.SHOTS_DIR || ""
const WEB = "https://qa-web.gravitre.app"
const API = "https://qa-api.gravitre.app"
const DRIVER = "http://127.0.0.1:4444"
const evidence = { label: "Disposable stack + locally built QA desktop package (not a release build)", steps: [] }
const step = (name, data = {}) => {
  evidence.steps.push({ name, ...data })
  console.log("STEP", name, JSON.stringify(data).slice(0, 300))
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

async function json(url, init = {}) {
  const r = await fetch(url, init)
  const text = await r.text()
  let body = null
  try { body = JSON.parse(text) } catch { body = text }
  return { status: r.status, body }
}

// --- disposable identities ------------------------------------------------------------------------------
async function identity(prefix) {
  const email = `${prefix}-${randomUUID()}@example.test`
  const password = randomUUID()
  const h = { apikey: LOCAL.ANON_KEY, "content-type": "application/json" }
  const s = await json(`${LOCAL.API_URL}/auth/v1/signup`, { method: "POST", headers: h, body: JSON.stringify({ email, password }) })
  if (s.status >= 300) throw new Error(`signup ${s.status}`)
  const t = await json(`${LOCAL.API_URL}/auth/v1/token?grant_type=password`, { method: "POST", headers: h, body: JSON.stringify({ email, password }) })
  const auth = { Authorization: `Bearer ${t.body.access_token}`, "content-type": "application/json" }
  const orgs = await json(`${API}/api/organizations`, { headers: auth })
  return { email, password, auth, org: orgs.body.organizations[0] }
}

// --- WebDriver (tauri-driver -> WebKitWebDriver) -------------------------------------------------------------
let sid = null
async function wd(method, path, body) {
  const r = await json(`${DRIVER}/session${sid ? `/${sid}` : ""}${path}`, {
    method, headers: { "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined,
  })
  if (r.status >= 300) throw new Error(`webdriver ${method} ${path} ${r.status} ${JSON.stringify(r.body).slice(0, 300)}`)
  return r.body.value
}
const run = (script, args = []) => wd("POST", "/execute/sync", { script, args })
const bodyText = () => run("return document.body.innerText")
async function waitText(re, ms = 60_000) {
  const t0 = Date.now()
  let last = ""
  while (Date.now() - t0 < ms) {
    last = await bodyText().catch(() => "")
    if (re.test(last)) return last
    await sleep(500)
  }
  throw new Error(`desktop never showed ${re}; last: ${last.slice(0, 300)}`)
}
const clickButton = (label) =>
  run(`const b=[...document.querySelectorAll('button')].find(e=>e.innerText.trim()===arguments[0]); if(!b) return false; b.click(); return true`, [label])
async function desktopShot(name) {
  if (!SHOTS) return
  const png = await wd("GET", "/screenshot")
  fs.writeFileSync(`${SHOTS}/${name}.png`, Buffer.from(png, "base64"))
}
const opened = () => (fs.existsSync(OPENED) ? fs.readFileSync(OPENED, "utf-8").split("\n").filter(Boolean) : [])
async function nextOpened(before, ms = 30_000) {
  const t0 = Date.now()
  while (Date.now() - t0 < ms) {
    const now = opened()
    if (now.length > before) return now[now.length - 1]
    await sleep(300)
  }
  throw new Error("desktop opened no browser link")
}


// Same sign-in as e2e/helpers/auth.ts (loginWithPassword / setSelectedOrg), in plain JS for Node.
async function settle(page, fn, attempts = 4) {
  for (let a = 1; ; a++) {
    await page.waitForLoadState("domcontentloaded").catch(() => undefined)
    try { return await fn() } catch (e) {
      if (!/Execution context was destroyed|navigation/i.test(String(e)) || a >= attempts) throw e
      await page.waitForTimeout(500 * a)
    }
  }
}
async function loginWithPassword(page, email, password) {
  await page.goto("/login?intent=login")
  await page.waitForFunction(() => Boolean(window.__GRAVITRE_AUTH_TEST), undefined, { timeout: 60_000 })
  const form = page.locator("form:visible").filter({ has: page.getByPlaceholder("you@company.com") })
  await form.first().waitFor({ timeout: 30_000 })
  await form.getByPlaceholder("you@company.com").fill(email)
  await form.getByPlaceholder("Enter your password").fill(password)
  const token = page.waitForResponse((r) => new URL(r.url()).pathname === "/auth/v1/token" && r.request().method() === "POST", { timeout: 30_000 })
  await form.getByRole("button", { name: "Sign in" }).click()
  const r = await token
  if (!r.ok()) throw new Error(`browser sign-in ${r.status()}`)
  await page.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: 90_000 })
}
// The app reloads the document once after sign-in; a navigation racing that reload is aborted. Retry once.
async function gotoSettled(page, url) {
  for (let a = 1; ; a++) {
    try { return await page.goto(url) } catch (e) {
      if (!/ERR_ABORTED/.test(String(e)) || a >= 3) throw e
      await page.waitForLoadState("load").catch(() => {})
      await page.waitForTimeout(1500)
    }
  }
}
async function setSelectedOrg(page, id, name) {
  await settle(page, () => page.evaluate(([k, org]) => localStorage.setItem(k, JSON.stringify(org)), ["gravitre:selectedOrg", { id, name }]))
}

// --- main ------------------------------------------------------------------------------------------------------
const egress = []
let browser
try {
  const owner = await identity("desktop-qa")
  const W1 = owner.org
  const w2 = await json(`${API}/api/organizations`, { method: "POST", headers: owner.auth, body: JSON.stringify({ name: "Second workspace (QA)" }) })
  if (w2.status >= 300) throw new Error(`create W2 ${w2.status} ${JSON.stringify(w2.body).slice(0, 200)}`)
  const W2 = w2.body.organization ?? w2.body
  const outsider = await identity("desktop-outsider")
  for (const org of [W1.id, W2.id]) await json(`${API}/api/onboarding/skip`, { method: "POST", headers: { ...owner.auth, "x-org-id": org } })
  step("seeded identities", { w1: W1.id, w2: W2.id, unrelatedWorkspace: outsider.org.id })

  // Desktop app session
  sid = null
  const created = await json(`${DRIVER}/session`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ capabilities: { alwaysMatch: { browserName: "wry", "tauri:options": { application: APP } } } }),
  })
  if (created.status >= 300) throw new Error(`session ${created.status} ${JSON.stringify(created.body).slice(0, 400)}`)
  sid = created.body.value.sessionId
  const first = await waitText(/Sign in to Gravitre|can't sign in|won't start/)
  step("desktop started", { screen: first.replace(/\s+/g, " ").slice(0, 200), qaHostShown: first.includes("qa-web.gravitre.app") })
  if (!/Sign in to Gravitre/.test(first)) throw new Error("QA app refused to start")
  await desktopShot("01-desktop-sign-in")

  const before = opened().length
  if (!(await clickButton("Sign in with your browser"))) throw new Error("no sign-in button")
  const connectUrl = await nextOpened(before)
  const waiting = await waitText(/Finish signing in in your browser/)
  const shownCode = (waiting.match(/\b([A-Z0-9]{3}) ?([A-Z0-9]{3})\b/) || []).slice(1).join("")
  const cu = new URL(connectUrl)
  step("desktop opened connect page", {
    origin: cu.origin, path: cu.pathname, code: cu.searchParams.get("code"), codeShownInApp: shownCode,
    carriesChallengeOnly: cu.searchParams.has("code_challenge") && !/verifier|token/i.test(cu.search),
  })
  await desktopShot("02-desktop-waiting")

  // Browser signed in to W1
  browser = await chromium.launch({
    executablePath: process.env.PW_CHROMIUM_PATH || undefined,
    // Everything except the two loopback QA hosts goes to the local deny proxy, which logs and refuses it.
    proxy: { server: "http://127.0.0.1:18999", bypass: "qa-web.gravitre.app,qa-api.gravitre.app" },
  })
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, baseURL: WEB })
  await ctx.route((url) => !["qa-web.gravitre.app", "qa-api.gravitre.app", "localhost", "127.0.0.1"].includes(url.hostname), (r) => {
    egress.push(new URL(r.request().url()).host)
    return r.abort("blockedbyclient")
  })
  const page = await ctx.newPage()
  const consoleErrors = []
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text().slice(0, 200)) })
  const httpErrors = []
  const pageErrors = []
  page.on("pageerror", (e) => pageErrors.push(`${new URL(page.url()).pathname}: ${String(e && e.stack ? e.stack : e).slice(0, 600)}`))
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) pageErrors.push(`console ${new URL(page.url()).pathname}: ${m.text().slice(0, 600)}`) })
  page.on("response", (r) => { if (r.status() >= 400) httpErrors.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`) })
  const cdp = await ctx.newCDPSession(page)
  await cdp.send("Page.enable")
  const appLinks = []
  cdp.on("Page.frameRequestedNavigation", (e) => { if (/^gravitre(-qa)?:/.test(e.url)) appLinks.push(e.url) })

  await loginWithPassword(page, owner.email, owner.password)
  await setSelectedOrg(page, W1.id, W1.name)
  await page.waitForTimeout(3000)
  await gotoSettled(page, connectUrl)
  const connectText = (await page.locator("body").innerText()).replace(/\s+/g, " ")
  step("browser connect page", { showsCode: connectText.includes(cu.searchParams.get("code")) || connectText.includes(`${shownCode.slice(0, 3)} ${shownCode.slice(3)}`) })
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/03-web-connect.png` })
  await page.getByRole("button", { name: /Authorize/i }).click()
  for (let i = 0; i < 60 && !appLinks.length; i++) await sleep(500)
  if (!appLinks.length) throw new Error(`browser produced no gravitre-qa link; page: ${(await page.locator("body").innerText()).slice(0, 300)}`)
  const back = new URL(appLinks[0])
  step("browser handed back", {
    scheme: back.protocol, host: back.host || back.pathname, orgIsW1: back.searchParams.get("org_id") === W1.id,
    carriesToken: /access_token|refresh_token/.test(back.search), codeMatches: back.searchParams.get("code") === cu.searchParams.get("code"),
  })

  // Deliver the link the way the OS does: a second launch with the URL; single-instance forwards it.
  const second = spawn(APP, [appLinks[0]], { env: process.env, stdio: "ignore" })
  await new Promise((r) => second.on("exit", r))
  const signed = await waitText(/You're signed in|doesn't match|wasn't complete|expired|couldn't/i)
  step("desktop redeemed handoff", { screen: signed.replace(/\s+/g, " ").slice(0, 220), showsW1: signed.includes(W1.name), showsW2: signed.includes(W2.name ?? "Second workspace (QA)") })
  await desktopShot("04-desktop-signed-in")
  if (!/You're signed in/.test(signed)) throw new Error("desktop did not sign in")

  // Replay: the same link again must not sign in a second time.
  const replay = spawn(APP, [appLinks[0]], { env: process.env, stdio: "ignore" })
  await new Promise((r) => replay.on("exit", r))
  await sleep(2000)
  step("replayed handoff link", { screen: (await bodyText()).replace(/\s+/g, " ").slice(0, 200) })

  await clickButton("Get started")
  await waitText(/Open Gravitre/)
  await desktopShot("05-desktop-home")
  const before2 = opened().length
  if (!(await clickButton("Open Gravitre"))) throw new Error("no Open Gravitre")
  const webLink = new URL(await nextOpened(before2))
  step("desktop opened web app", { origin: webLink.origin, path: webLink.pathname, wsIsW1: webLink.searchParams.get("ws") === W1.id, env: webLink.searchParams.get("env") })

  // The desktop's link opens in a new tab of the same signed-in browser, as the OS default browser does.
  const tab = await ctx.newPage()
  tab.on("pageerror", (e) => pageErrors.push(`${new URL(tab.url()).pathname}: ${String(e && e.stack ? e.stack : e).slice(0, 600)}`))
  tab.on("response", (r) => { if (r.status() >= 400) httpErrors.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`) })
  // Browser already in W1: no mismatch notice.
  const notice = () => tab.getByTestId("workspace-link-notice")
  const noticeState = async () => {
    const n = notice()
    const shown = await n.isVisible().catch(() => false)
    if (!shown) return { shown: false }
    const btn = n.getByRole("button")
    return { shown: true, text: (await n.locator("p").innerText()).trim(), button: (await btn.count()) ? (await btn.innerText()).trim() : null }
  }
  await gotoSettled(tab, webLink.toString())
  await tab.waitForTimeout(4000)
  const sameText = (await tab.locator("body").innerText()).replace(/\s+/g, " ")
  step("web in same workspace", { notice: await noticeState(), tagsDroppedFromUrl: !new URL(tab.url()).searchParams.has("ws"), path: new URL(tab.url()).pathname, headerShowsW1: sameText.includes(W1.name) })
  if (SHOTS) await tab.screenshot({ path: `${SHOTS}/06-web-same-workspace.png` })

  // Browser in W2: told, offered W1, nothing switches by itself.
  await setSelectedOrg(tab, W2.id, W2.name ?? "Second workspace (QA)")
  await gotoSettled(tab, webLink.toString())
  await tab.waitForTimeout(4000)
  const otherText = (await tab.locator("body").innerText()).replace(/\s+/g, " ")
  const offered = otherText.includes(W1.name)
  const activeBefore = await tab.evaluate(() => Object.entries(localStorage).filter(([k]) => /org/i.test(k)).map(([k, v]) => [k, v.slice(0, 120)]))
  step("web in other workspace", { notice: await noticeState(), offersW1: offered, stillInW2: JSON.stringify(activeBefore).includes(W2.id) })
  if (SHOTS) await tab.screenshot({ path: `${SHOTS}/07-web-other-workspace.png` })
  const switchBtn = notice().getByRole("button")
  if (await switchBtn.isVisible().catch(() => false)) {
    await tab.waitForLoadState("networkidle").catch(() => {})
    const switched = tab.waitForResponse((r) => /\/api\/organizations\/[^/]+\/switch$/.test(new URL(r.url()).pathname), { timeout: 20_000 })
      .then((r) => ({ status: r.status(), toW1: r.url().includes(W1.id) }), () => null)
    evidence.beforeSwitchClick = await tab.evaluate(() => ({ sel: localStorage.getItem("gravitre:selectedOrg"), btn: document.querySelector('[data-testid="workspace-link-notice"] button')?.outerHTML.slice(0, 200) }))
    await switchBtn.click()
    let sw = await switched
    if (!sw) { await switchBtn.click().catch(() => {}); sw = { retried: true, ...(await tab.waitForResponse((r) => /\/switch$/.test(r.url()), { timeout: 20_000 }).then((r) => ({ status: r.status() }), () => ({ status: null }))) } }
    evidence.switchRequest = sw
    await tab.waitForLoadState("load")
    await tab.waitForTimeout(4000)
    const afterSel = await tab.evaluate(() => Object.entries(localStorage).filter(([k]) => /org/i.test(k)).map(([k, v]) => [k, v.slice(0, 120)]))
    step("web after choosing switch", { selectionNowW1: JSON.stringify(afterSel).includes(W1.id), notice: await noticeState(), tagsDroppedFromUrl: !new URL(tab.url()).searchParams.has("ws") })
    if (SHOTS) await tab.screenshot({ path: `${SHOTS}/08-web-after-switch.png` })
  } else step("web after choosing switch", { switchButton: false })

  // A link tagged with a workspace this person isn't in: no switch is offered.
  const foreign = new URL(webLink.toString())
  foreign.searchParams.set("ws", outsider.org.id)
  await gotoSettled(tab, foreign.toString())
  await tab.waitForTimeout(4000)
  const foreignText = (await tab.locator("body").innerText()).replace(/\s+/g, " ")
  step("web with unrelated workspace tag", {
    notice: await noticeState(), namesUnrelatedWorkspace: foreignText.includes(outsider.org.name),
    selectionUnchanged: JSON.stringify(await tab.evaluate(() => localStorage.getItem("gravitre:selectedOrg"))).includes(W1.id),
  })
  if (SHOTS) await tab.screenshot({ path: `${SHOTS}/09-web-unrelated-tag.png` })
  evidence.consoleErrors = consoleErrors
  evidence.httpErrors = [...new Set(httpErrors)]
  evidence.pageErrors = pageErrors
} catch (e) {
  evidence.firstFailure = String(e && e.message ? e.message : e)
  console.error("FAIL", evidence.firstFailure)
} finally {
  evidence.browserNonLoopbackAttempts = egress
  if (sid) await wd("DELETE", "").catch(() => {})
  if (browser) await browser.close()
  fs.writeFileSync(OUT, JSON.stringify(evidence, null, 2))
}
