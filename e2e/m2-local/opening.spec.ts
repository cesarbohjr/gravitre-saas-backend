import fs from "node:fs"
import { expect, test, type Page } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../helpers/auth"

// Driven by scripts/ci/m2/opening.py. A signed-in person asks in Settings that Voice names their news, opens Voice, loses the
// network, opens it again, types halfway, asks why and about something else, opens it three more times, turns it off, and gives an agent another voice and then the standard one again. What the page heard, said and showed is recorded;
// opening.py decides what is right.
type Session = { ready: boolean; audio: number; played: number; playedMs: number; said: string; errors: string[]; open: boolean }
type Input = { phase: string; org: string; orgName: string; out: string; ask: string; requester: { email: string; password: string } }
const input = JSON.parse(fs.readFileSync(process.env.M2_BROWSER ?? "", "utf-8")) as Input
type Told = { title?: string; conversation?: string; agent?: string }
const WORD_MS = 320 // As long as the stand-in speech takes: server.py.
const QUIET_MS = 8_000 // An opening starts well within this.

async function reached(name: string): Promise<Told> {
  const file = input.out.replace(/json$/, name)
  fs.writeFileSync(file, "reached")
  await expect.poll(() => fs.existsSync(`${file}.go`), { timeout: 180_000 }).toBe(true)
  await expect.poll(() => fs.readFileSync(`${file}.go`, "utf-8").length).toBeGreaterThan(0)
  return JSON.parse(fs.readFileSync(`${file}.go`, "utf-8")) as Told
}

function listen(page: Page, sockets: Session[]) {
  page.on("websocket", (ws) => {
    if (!new URL(ws.url()).pathname.includes("/voice/")) return
    const session: Session = { ready: false, audio: 0, played: 0, playedMs: 0, said: "", errors: [], open: true }
    sockets.push(session)
    ws.on("close", () => { session.open = false })
    ws.on("framesent", ({ payload }) => {
      const message = JSON.parse(String(payload)) as { type?: string; played_ms?: number }
      if (message.type === "playback.started") session.played++
      if (message.type === "playback.progress") session.playedMs = Math.max(session.playedMs, message.played_ms ?? 0)
    })
    ws.on("framereceived", ({ payload }) => {
      const message = JSON.parse(String(payload)) as { type?: string; delta?: string; error?: string }
      if (message.type === "session.ready") session.ready = true
      if (message.type === "audio") session.audio++
      if (message.type === "assistant_text") session.said += message.delta ?? ""
      if (message.type === "error") session.errors.push(message.error ?? "error")
    })
  })
}

test("what Voice says first", async ({ page }) => {
  test.skip(input.phase !== "opening")
  const sockets: Session[] = []
  const sessions: Record<string, Session[]> = {}
  listen(page, sockets)
  await loginWithPassword(page, input.requester.email, input.requester.password)
  await setSelectedOrg(page, input.org, input.orgName)

  const choose = async (what: "off" | "details") => {
    await page.goto("/settings?section=notifications")
    await page.getByRole("combobox", { name: "What Voice says first" }).selectOption(what)
    const answered = page.waitForResponse((r) => r.url().includes("/notifications/preferences") && r.request().method() === "PATCH")
    await page.getByRole("button", { name: /^Save/ }).click()
    return (await answered).status()
  }
  const saved = await choose("details")

  const start = page.getByRole("button", { name: "Start voice", exact: true })
  let chat = `/ai?c=${crypto.randomUUID()}` // Nothing is there yet: the page starts a conversation of its own.
  const open = async () => {
    await page.goto(chat)
    await page.waitForFunction(() => Boolean(window.__gravitreApiFetch))
    await expect(start).toBeEnabled({ timeout: 120_000 })
    // The page is still loading, on a site that builds each route when first asked: wait behind that, as overtalk.spec.ts explains.
    await page.evaluate(() => fetch("/api/voice/status").then((answer) => answer.status))
    const from = sockets.length
    await start.click()
    return from
  }
  const end = async (name: string, from: number) => {
    await page.getByRole("button", { name: "End voice session" }).first().click()
    await expect(start).toBeVisible()
    sessions[name] = sockets.slice(from)
  }
  const quiet = async (name: string) => {
    const from = await open()
    await expect.poll(() => sockets[from]?.ready, { timeout: 60_000 }).toBe(true)
    await page.waitForTimeout(QUIET_MS)
    await end(name, from)
  }

  await page.goto(chat)
  await expect(start).toBeEnabled({ timeout: 120_000 })
  const { title = "" } = await reached("asked")
  let from = await open()
  await expect.poll(() => sockets.length - from > 1 && sockets.at(-1)?.ready, { timeout: 90_000 }).toBe(true)
  await page.waitForTimeout(QUIET_MS)
  await end("dropped", from)
  await reached("dropped")

  from = await open()
  // Until they have heard the news itself, and not yet where to find it.
  await expect.poll(() => sockets[from]?.playedMs ?? 0, { timeout: 60_000, intervals: [50] }).toBeGreaterThan((title.split(/\s+/).length + 1) * WORD_MS)
  const composer = page.getByRole("textbox", { name: "Message Gravitre" })
  for (const words of ["What is waiting for me?", "Why?", input.ask]) {
    await composer.fill(words)
    await composer.press("Enter")
    await page.waitForTimeout(9_000)
  }
  await end("heard", from)
  chat = `/ai?c=${(await reached("interrupted")).conversation}`
  await page.goto(chat)
  await expect(page.locator("body")).toContainText("What is waiting for me?", { timeout: 60_000 })
  // Its own copy, painted first, doesn't have what Voice said. If the stored one never brings it, opening.py says so.
  await expect(page.locator("body")).toContainText(title, { timeout: 30_000 }).catch(() => undefined)
  const reloaded = await page.locator("body").innerText()

  await quiet("silent")
  const { title: next = "" } = await reached("silent")
  await page.reload()
  await page.getByRole("button", { name: /^Notifications/ }).first().click()
  const cleared = page.waitForResponse((r) => r.url().includes("/notifications") && r.request().method() !== "GET")
  await page.getByRole("button", { name: `Clear: ${next}` }).first().click()
  await cleared
  await quiet("cleared")
  await reached("cleared")
  await quiet("stale")
  await reached("stale")
  await choose("off")
  await quiet("off")
  await choose("details")

  const { agent } = await reached("voice")
  const profile = async () => {
    await page.goto(`/agents/${agent}`)
    await page.getByRole("tab", { name: "Personality" }).click()
    await expect(page.getByRole("button", { name: /^Preview / }).first()).toBeVisible({ timeout: 60_000 })
  }
  const save = async () => {
    const answered = page.waitForResponse((r) => new URL(r.url()).pathname.endsWith(`/api/agents/${agent}`) && r.request().method() === "PATCH")
    await page.getByRole("button", { name: "Save personality" }).click()
    return (await answered).status()
  }
  const inUse = () => page.locator("div[aria-live=polite]").filter({ hasText: /^(Selected|Using)/ }).first().innerText()
  await profile()
  const voice: Record<string, unknown> = { before: await inUse() }
  const other = page.locator("button[aria-pressed=false]").filter({ hasText: "Eddie" }).first()
  await other.click()
  voice.chosen = await save()
  await profile()
  await expect(page.locator("button[aria-pressed=true]").filter({ hasText: "Eddie" })).toBeVisible()
  voice.afterReload = await inUse()
  await reached("chosen")
  await page.getByRole("button", { name: "Use the standard voice" }).click()
  voice.reset = await save()
  await profile()
  voice.afterReset = await inUse()

  // Typed: the Goal's own record answers at once, and the documents take longer. What the page says in between is what this is about.
  await reached("two_parts")
  await page.goto(chat)
  await expect(start).toBeEnabled({ timeout: 120_000 })
  await page.evaluate(() => {
    const seen: string[][] = []
    ;(window as unknown as { twoParts: string[][] }).twoParts = seen
    new MutationObserver(() => {
      const reply = [...document.querySelectorAll<HTMLElement>("[data-message-id]")].at(-1)
      const said = reply?.innerText ?? ""
      if (!said.includes("Its latest run")) return
      const now = [said.includes("in your documents too") ? "both parts" : "first part", [...(reply?.querySelectorAll<HTMLElement>("[role=status]") ?? [])].map((status) => status.innerText.trim()).filter(Boolean).join()]
      if (now.join() !== seen.at(-1)?.join()) seen.push(now)
    }).observe(document.body, { childList: true, subtree: true, characterData: true })
  })
  await composer.fill(`${input.ask} Check our documents too.`)
  await composer.press("Enter")
  await expect(page.locator("[data-message-id]").last()).toContainText("in your documents too", { timeout: 60_000 })
  await page.waitForTimeout(3_000)
  const twoParts = await page.evaluate(() => (window as unknown as { twoParts: string[][] }).twoParts)

  await reached("off")
  from = sockets.length
  await start.click()
  await page.waitForTimeout(QUIET_MS)
  sessions.removed = sockets.slice(from)
  fs.writeFileSync(input.out, JSON.stringify({ saved, sessions, reloaded, voice, twoParts }, null, 2))
})
