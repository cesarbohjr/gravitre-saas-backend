// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"
import { App } from "../App"
import { createSessionKeeper } from "../lib/session-keeper"
import type { SecureStore } from "../lib/secure-store"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const APP = "https://gravitre.app"

/** Store prep O2 (founder decision 2026-12-13): the account sheet links to the public deletion page. */
describe("Delete account in the app", () => {
  let host: HTMLDivElement
  let root: Root
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals() })

  it("opens the signed-in app origin's /delete-account in the browser and keeps the phone signed in", async () => {
    host = document.createElement("div"); document.body.append(host); root = createRoot(host)
    const calls: string[] = []
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      const path = new URL(url).pathname
      calls.push(path)
      if (path === "/api/auth/me") return Response.json({ name: "Sam Rivera", organizations: [{ id: "org-a", name: "Acme" }] })
      return Response.json({ approvals: [] })
    }))
    const values = new Map([["session", JSON.stringify({ accessToken: "t", refreshToken: "r", expiresAt: null, orgId: "org-a", environment: "production", apiBase: "https://gravitre-saas-backend-production.up.railway.app", appBase: APP })]])
    const store: SecureStore = { kind: "native", async get(n) { return values.get(n) ?? null }, async set(n, v) { values.set(n, v) }, async delete(n) { values.delete(n) } }
    const opened: string[] = []
    const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
    await act(async () => root.render(<App keeper={createSessionKeeper(store)} openWeb={async (url) => { opened.push(url); return true }} listenForLinks={() => () => {}} />))
    await flush(); await flush()
    await act(async () => (host.querySelector(".avatar-btn") as HTMLButtonElement).click())
    const del = [...host.querySelectorAll("button")].find((b) => b.textContent === "Delete account") as HTMLButtonElement
    expect(del).toBeDefined()
    await act(async () => del.click())
    expect(opened).toEqual([`${APP}/delete-account`])
    expect(host.querySelector("#account-sheet")).toBeNull()
    expect(values.has("session")).toBe(true)
    expect(calls).not.toContain("/api/auth/companion-logout")
  })
})
