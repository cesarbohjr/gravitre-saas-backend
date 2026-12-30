import fs from "node:fs"
import { expect, test } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../helpers/auth"

// Driven by scripts/ci/m2/overtalk.py. The page listens to its own sound output, at the last point before the machine takes it, and
// writes down when it was audible. overtalk.py talks over it, cuts the connection, and decides what the times mean.
// matched.py uses the same page to ask one question by speaking and by typing, and also needs when the answer could be read.
type Input = { phase: string; org: string; orgName: string; conversation: string; out: string; requester: { email: string; password: string }; useful?: string }
type Heard = { from: number; to: number | null }
type Socket = { openedAt: number; ready: boolean; readyAt: number; errors: string[] }
declare global { interface Window { __m2Heard?: { heard: Heard[]; latency: number; sound: string }; __m2Read?: number[] } }
// 60 ms without sound ends a stretch: a breath between two words doesn't. It ended at the last block that had any.
const EAR = `registerProcessor("m2-ear", class extends AudioWorkletProcessor {
  process([input]) {
    const now = Date.now()
    if (input.some((channel) => channel.some((s) => Math.abs(s) > 0.003))) {
      this.loud = now
      if (!this.from) { this.from = now; this.port.postMessage({ from: now, to: null }) }
    } else if (this.from && now - this.loud > 60) { this.port.postMessage({ from: this.from, to: this.loud }); this.from = 0 }
    return true
  }
})`
const input = JSON.parse(fs.readFileSync(process.env.M2_BROWSER ?? "", "utf-8")) as Input

test.use({ bypassCSP: true }) // Only so that the listener can be loaded; the page's own rules are tested by the other journeys.

test("talking over the reply", async ({ page }) => {
  test.skip(input.phase !== "overtalk" && input.phase !== "matched")
  test.setTimeout(1_500_000)
  // Its own thread does the listening, so a busy page can't blur the times.
  await page.addInitScript((code) => {
    const kept = { heard: [] as Heard[], latency: 0, sound: "none" }
    window.__m2Heard = kept
    const ears = new WeakMap<BaseAudioContext, Promise<AudioNode>>()
    const connect = AudioNode.prototype.connect as (this: AudioNode, ...to: unknown[]) => AudioNode
    AudioNode.prototype.connect = function (this: AudioNode, ...to: unknown[]) {
      const context = this.context
      if (to[0] instanceof AudioDestinationNode && context instanceof AudioContext) {
        kept.sound = context.state
        context.addEventListener("statechange", () => { kept.sound = context.state })
        if (!ears.has(context)) {
          ears.set(context, context.audioWorklet.addModule(URL.createObjectURL(new Blob([code], { type: "text/javascript" }))).then(() => {
            const ear = new AudioWorkletNode(context, "m2-ear")
            ear.port.onmessage = ({ data }) => {
              const { from, to } = data as Heard
              if (to === null) kept.heard.push({ from, to })
              else Object.assign(kept.heard.find((h) => h.from === from)!, { to })
              kept.latency = Math.round(1000 * (context.baseLatency + (context.outputLatency || 0)))
            }
            connect.call(ear, context.destination) // Silent: it only keeps the ear running.
            return ear
          }))
        }
        void ears.get(context)!.then((ear) => connect.call(this, ear))
      }
      return connect.apply(this, to)
    } as AudioNode["connect"]
  }, EAR)
  // When an answer that says what they asked about could first be read: one time for each answer.
  await page.addInitScript((useful) => {
    if (!useful) return
    const read: number[] = (window.__m2Read = [])
    const known = new Set<string>()
    let live = false
    addEventListener("DOMContentLoaded", () => new MutationObserver(() => {
      const row = document.querySelector("[data-live-voice-turn]")
      const said = Boolean(row?.textContent?.includes(useful))
      if (said && !live) read.push(Date.now())
      live = said
      for (const message of document.querySelectorAll<HTMLElement>("[data-message-id]")) {
        const id = message.dataset.messageId ?? ""
        if (known.has(id) || !message.textContent?.includes(useful)) continue
        known.add(id)
        if (!id.startsWith("voice-")) read.push(Date.now()) // A Voice turn was timed while it was live.
      }
    }).observe(document.body, { childList: true, subtree: true, characterData: true }))
  }, input.useful ?? "")
  // This journey uses the site as it's built for production, which passes sign-in on to a hosted project only. Here it's the local one.
  if (input.phase === "matched") {
    await page.route("http://localhost:3000/auth/v1/**", (route) => route.continue({ url: route.request().url().replace("localhost:3000", "127.0.0.1:54321") }))
  }
  const sockets: Socket[] = []
  const texts: number[] = []
  const told: number[] = [] // When the page was told to stop.
  page.on("websocket", (ws) => {
    if (!new URL(ws.url()).pathname.includes("/voice/")) return
    const socket: Socket = { openedAt: Date.now(), ready: false, readyAt: 0, errors: [] }
    sockets.push(socket)
    ws.on("framereceived", ({ payload }) => {
      const message = JSON.parse(String(payload)) as { type?: string; delta?: string; error?: string }
      if (message.type === "session.ready") Object.assign(socket, { ready: true, readyAt: Date.now() })
      if (message.type === "assistant_text" && message.delta?.trim()) texts.push(Date.now())
      if (message.type === "speech.interrupted") told.push(Date.now())
      if (message.type === "error") socket.errors.push(message.error ?? "error")
    })
  })
  await loginWithPassword(page, input.requester.email, input.requester.password)
  await setSelectedOrg(page, input.org, input.orgName)
  await page.goto(`/ai?c=${input.conversation}`)
  await page.waitForFunction(() => Boolean(window.__gravitreApiFetch))
  const start = page.getByRole("button", { name: "Start voice", exact: true })
  await expect(start).toBeEnabled({ timeout: 120_000 })
  // This development site builds a route the first time it's asked for, and the browser asks for six things at once. Asked by
  // the page itself, this waits behind everything the page is still loading, which can outlast the time Voice waits for it.
  await page.evaluate(() => fetch("/api/voice/status").then((answer) => answer.status))
  await start.click()

  const signal = (name: string) => input.out.replace(/json$/, name)
  const seen = async () => ({ ...(await page.evaluate(() => window.__m2Heard!)), read: await page.evaluate(() => window.__m2Read ?? []), done, sockets, texts, told, now: Date.now() })
  const composer = page.getByRole("textbox", { name: "Message Gravitre" })
  const done: { n: number; at: number }[] = [] // What matched.py asked the person to do, and when they had.
  const act = async () => {
    if (!fs.existsSync(signal("do"))) return
    const { n, what, text } = JSON.parse(fs.readFileSync(signal("do"), "utf-8")) as { n: number; what: string; text: string }
    if (n <= (done.at(-1)?.n ?? 0)) return
    if (what === "type") {
      await expect(composer).toBeEnabled({ timeout: 30_000 })
      await composer.fill(text)
      const at = Date.now() // Before the key goes down, so nothing is left out.
      await composer.press("Enter")
      done.push({ n, at })
      return
    }
    if (what === "stop") await page.getByRole("button", { name: "End voice session" }).first().click()
    await expect(start).toBeEnabled({ timeout: 60_000 })
    if (what === "start") await start.click()
    done.push({ n, at: Date.now() })
  }
  while (!fs.existsSync(signal("go"))) {
    await act()
    fs.writeFileSync(signal("part"), JSON.stringify(await seen()))
    fs.renameSync(signal("part"), signal("live"))
    await page.waitForTimeout(50)
  }
  const shown = (await page.locator("body").innerText()).slice(0, 4000)
  const messages = await page.locator("[data-message-id]").evaluateAll((all) => all.map((m) => ({ id: (m as HTMLElement).dataset.messageId ?? "", text: m.textContent ?? "" })))
  fs.writeFileSync(input.out, JSON.stringify({ ...(await seen()), shown, messages }, null, 2))
  if (input.phase === "matched") return
  await page.getByRole("button", { name: "End voice session" }).first().click()
  await expect(start).toBeVisible()
})
