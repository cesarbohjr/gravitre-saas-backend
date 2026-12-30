import fs from "node:fs"
import { expect, test } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../helpers/auth"

// Driven by scripts/ci/m2/talk.py: the requester presses "Start voice" in an open conversation and hears where their Goal
// stands; the network goes away and the page comes back by itself; they end it. Then the website's own Voice route is asked
// the same, by them, by someone from another workspace and by nobody. What happened is recorded; talk.py decides what is right.
type Person = { email: string; password: string }
const input = JSON.parse(fs.readFileSync(process.env.M2_BROWSER ?? "", "utf-8")) as {
  phase: string; org: string; orgName: string; conversation: string; ask: string; out: string; requester: Person; outsider: Person
}
const WAITING = "latest run is waiting for approval"

test("talk on the website", async ({ page, browser }) => {
  test.skip(input.phase !== "talk")
  type Socket = { address: Record<string, unknown>; ready: boolean; audio: number; played: number; said: string; errors: string[]; open: boolean }
  const sockets: Socket[] = []
  page.on("websocket", (ws) => {
    const url = new URL(ws.url())
    if (!url.pathname.includes("/voice/")) return
    // The address carries the person's session: only whether it was there is kept.
    const socket: Socket = {
      address: { origin: url.origin, path: url.pathname, org: url.searchParams.get("org_id"), conversation: url.searchParams.get("conversation_id"), signed: Boolean(url.searchParams.get("access_token")) },
      ready: false, audio: 0, played: 0, said: "", errors: [], open: true,
    }
    sockets.push(socket)
    ws.on("close", () => { socket.open = false })
    // The page says so itself once sound is really being rendered.
    ws.on("framesent", ({ payload }) => { if ((JSON.parse(String(payload)) as { type?: string }).type === "playback.started") socket.played++ })
    ws.on("framereceived", ({ payload }) => {
      const message = JSON.parse(String(payload)) as { type?: string; delta?: string; error?: string }
      if (message.type === "session.ready") socket.ready = true
      if (message.type === "audio") socket.audio++
      if (message.type === "assistant_text") socket.said += message.delta ?? ""
      if (message.type === "error") socket.errors.push(message.error ?? "error")
    })
  })

  await loginWithPassword(page, input.requester.email, input.requester.password)
  await setSelectedOrg(page, input.org, input.orgName)
  await page.goto(`/ai?c=${input.conversation}`)
  await page.waitForFunction(() => Boolean(window.__gravitreApiFetch))
  const start = page.getByRole("button", { name: "Start voice", exact: true })
  await expect(start).toBeEnabled({ timeout: 120_000 })
  // The page is still loading, on a site that builds each route when first asked: wait behind that, as overtalk.spec.ts explains.
  await page.evaluate(() => fetch("/api/voice/status").then((answer) => answer.status))
  await start.click()
  const heard = (n: number) => () => Boolean(sockets[n]?.ready && sockets[n].audio && sockets[n].played && sockets[n].said.includes(WAITING))
  await expect.poll(heard(0), { timeout: 120_000 }).toBe(true)
  await expect(page.locator("body")).toContainText(WAITING)
  const shown = await page.locator("body").innerText()

  const signal = (name: string) => input.out.replace(/json$/, name)
  fs.writeFileSync(signal("ready"), "ready")
  await expect.poll(() => fs.existsSync(signal("go")), { timeout: 60_000 }).toBe(true)
  await expect.poll(heard(1), { timeout: 120_000 }).toBe(true)
  await page.getByRole("button", { name: "End voice session" }).first().click()
  await expect(start).toBeVisible()
  await page.waitForTimeout(4_000) // Longer than a reconnect waits.
  const afterEnd = { sockets: sockets.length, open: sockets.filter((s) => s.open).length, start: await start.isEnabled() }

  const ask = { text: input.ask, conversation_id: input.conversation }
  const turn = await page.evaluate(async ({ body, org }) => {
    const answer = await window.__gravitreApiFetch!("/api/voice/session/turn", {
      method: "POST", headers: { "content-type": "application/json", "x-org-id": org }, body: JSON.stringify(body),
    })
    const events = (await answer.text()).split("\n").filter(Boolean).map((line) => JSON.parse(line) as { type: string; delta?: string })
    return {
      status: answer.status, type: answer.headers.get("content-type") ?? "", first: events[0]?.type, events: [...new Set(events.map((e) => e.type))],
      said: events.filter((e) => e.type === "voice.text.delta").map((e) => e.delta ?? "").join(""),
    }
  }, { body: ask, org: input.org })

  const other = await browser.newContext()
  const theirs = await other.newPage()
  await loginWithPassword(theirs, input.outsider.email, input.outsider.password)
  await theirs.waitForFunction(() => Boolean(window.__gravitreApiFetch))
  const stranger = await theirs.evaluate(async ({ body, org }) => {
    const answer = await window.__gravitreApiFetch!("/api/voice/session/turn", {
      method: "POST", headers: { "content-type": "application/json", "x-org-id": org }, body: JSON.stringify(body),
    })
    return { status: answer.status, body: (await answer.text()).slice(0, 600) }
  }, { body: ask, org: input.org })
  await other.close()
  const out = await browser.newContext()
  const nobody = await out.request.post(new URL("/api/voice/session/turn", page.url()).href, { data: ask, headers: { "x-org-id": input.org } })
  const refused = { stranger, nobody: { status: nobody.status(), body: (await nobody.text()).slice(0, 600) } }
  await out.close()
  fs.writeFileSync(input.out, JSON.stringify({ sockets, shown, afterEnd, turn, refused }, null, 2))
})
