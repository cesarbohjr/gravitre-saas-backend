// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { DesktopSession } from "../lib/session"
import { StoreProvider, useStore } from "../store"
import { Settings } from "../views/Settings"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/**
 * FRONT-006 · Desktop entry to the MSP Clients page, through the real view and the real store:
 * Settings › Manage on web › "Clients (partners)" → store.web → openWeb → safeLink → the native
 * `open_web_deep_link` command. The web page (apps/web, lib/workspace-link.ts) only offers writes
 * when `ws`/`env` match the browser's active workspace, so these two parameters are the contract.
 */
const opened: string[] = []
const invoke = vi.fn(async (cmd: string, args?: { path?: string }) => {
  if (cmd === "open_web_deep_link") return void opened.push(String(args?.path))
  return null
})
vi.mock("@tauri-apps/api/core", () => ({ invoke }))

const STAGING: DesktopSession = {
  accessToken: "t",
  refreshToken: "r",
  expiresAt: null,
  orgId: "org_msp_a",
  environment: "staging",
  apiBase: "https://api.staging.gravitre.app",
  appBase: "https://staging.gravitre.app",
}

let latest: ReturnType<typeof useStore> | null = null
function Probe() {
  latest = useStore()
  return null
}

beforeEach(() => {
  opened.length = 0
  invoke.mockClear()
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200, headers: { "content-type": "application/json" } })))
})
afterEach(() => {
  vi.unstubAllGlobals()
  latest = null
  localStorage.clear()
  document.body.innerHTML = ""
})

async function mount(start: DesktopSession) {
  const host = document.createElement("div")
  document.body.appendChild(host)
  const root = createRoot(host)
  let session = start
  const render = () =>
    root.render(
      <StoreProvider
        session={session}
        onSession={(next) => {
          if (next) session = next
          render()
        }}
      >
        <Probe />
        <Settings release={null} />
      </StoreProvider>,
    )
  await act(async () => render())
  return { host, root }
}

function clientsButton(host: HTMLElement): HTMLButtonElement {
  const button = [...host.querySelectorAll("button")].find((b) => b.textContent?.trim() === "Clients (partners)")
  if (!button) throw new Error("Settings has no 'Clients (partners)' entry")
  return button as HTMLButtonElement
}

describe("Desktop Settings › Clients (partners) opens the web Clients page for this session", () => {
  it("hands the OS the session's web origin, /settings/clients, and the active workspace and environment", async () => {
    const { host, root } = await mount(STAGING)
    await act(async () => clientsButton(host).click())
    await vi.waitFor(() => expect(opened).toHaveLength(1))

    const url = new URL(opened[0])
    expect(url.origin).toBe("https://staging.gravitre.app")
    expect(url.pathname).toBe("/settings/clients")
    expect(url.searchParams.get("ws")).toBe("org_msp_a")
    expect(url.searchParams.get("env")).toBe("staging")
    expect([...url.searchParams.keys()].sort()).toEqual(["env", "ws"])
    await act(async () => root.unmount())
  })

  it("follows a workspace switch: the next click is tagged with the new workspace, never the old one", async () => {
    const { host, root } = await mount(STAGING)
    await act(async () => latest!.switchWorkspace("org_msp_b", { view: "settings" } as never))
    await act(async () => clientsButton(host).click())
    await vi.waitFor(() => expect(opened).toHaveLength(1))

    const url = new URL(opened[0])
    expect(url.searchParams.get("ws")).toBe("org_msp_b")
    expect(url.searchParams.get("env")).toBe("staging")
    expect(opened[0]).not.toContain("org_msp_a")
    await act(async () => root.unmount())
  })
})
