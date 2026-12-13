// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { StoreProvider } from "../store"
import { UserMenu } from "../Overlays"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/** Store prep O2 (founder decision 2026-12-13): the account menu links to the public deletion page. */
const opened: string[] = []
const invoke = vi.fn(async (cmd: string, args?: { path?: string }) => {
  if (cmd === "open_web_deep_link") return void opened.push(String(args?.path))
  return null
})
vi.mock("@tauri-apps/api/core", () => ({ invoke }))

const SESSION: DesktopSession = {
  accessToken: "t",
  refreshToken: "r",
  expiresAt: null,
  orgId: "org_a",
  environment: "production",
  apiBase: "https://gravitre-saas-backend-production.up.railway.app",
  appBase: "https://gravitre.app",
}

beforeEach(() => {
  opened.length = 0
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200, headers: { "content-type": "application/json" } })))
})
afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
  document.body.innerHTML = ""
})

describe("Desktop account menu › Delete account", () => {
  it("opens the session's web origin /delete-account in the browser and doesn't sign out", async () => {
    const host = document.createElement("div")
    document.body.appendChild(host)
    const root = createRoot(host)
    const onSession = vi.fn()
    await act(async () => root.render(<StoreProvider session={SESSION} onSession={onSession}><UserMenu /></StoreProvider>))
    const del = [...host.querySelectorAll("button")].find((b) => b.textContent?.trim() === "Delete account") as HTMLButtonElement
    expect(del).toBeDefined()
    await act(async () => del.click())
    await vi.waitFor(() => expect(opened).toHaveLength(1))
    const url = new URL(opened[0])
    expect(url.origin).toBe("https://gravitre.app")
    expect(url.pathname).toBe("/delete-account")
    expect(onSession).not.toHaveBeenCalledWith(null)
    await act(async () => root.unmount())
  })
})
