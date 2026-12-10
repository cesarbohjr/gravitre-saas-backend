// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { App } from "../App"
import { createSessionKeeper } from "../lib/session-keeper"
import type { SecureStore } from "../lib/secure-store"
import { switchWorkspace, workspaceChoices, WORKSPACE_NOT_YOURS } from "../lib/workspaces"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const session = {
  accessToken: "access", refreshToken: "refresh", expiresAt: null,
  orgId: "org-a", environment: "production", apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app",
}
const me = {
  user_id: "u-1", email: "op@example.com", org_id: "org-a",
  organizations: [{ id: "org-a", name: "Acme", role: "admin" }, { id: "org-b", name: "Beta Client", role: "member" }],
}

function nativeStore(initial?: string): SecureStore & { values: Map<string, string> } {
  const values = new Map<string, string>(initial ? [["session", initial]] : [])
  return { kind: "native", values, async get(n) { return values.get(n) ?? null }, async set(n, v) { values.set(n, v) }, async delete(n) { values.delete(n) } }
}

describe("workspace choices and switching", () => {
  it("offers exactly Core's list, without duplicates", () => {
    expect(workspaceChoices(null)).toEqual([])
    const dup = { organizations: [...me.organizations, { id: "org-a", name: "Acme again", role: null }] }
    expect(workspaceChoices(dup).map((o) => o.id)).toEqual(["org-a", "org-b"])
  })

  it("refuses a workspace Core doesn't list and changes nothing", async () => {
    const keeper = createSessionKeeper(nativeStore())
    await keeper.save(session)
    const r = await switchWorkspace(keeper, { organizations: me.organizations }, "org-evil")
    expect(r).toEqual({ kind: "refused", message: WORKSPACE_NOT_YOURS })
    expect(keeper.get()!.orgId).toBe("org-a")
  })

  it("refuses while Core's list is unknown", async () => {
    const keeper = createSessionKeeper(nativeStore())
    await keeper.save(session)
    expect((await switchWorkspace(keeper, null, "org-b")).kind).toBe("refused")
  })

  it("switches only the workspace, keeps the environment and saves it securely", async () => {
    const store = nativeStore()
    const keeper = createSessionKeeper(store)
    await keeper.save({ ...session, environment: "staging" })
    const r = await switchWorkspace(keeper, { organizations: me.organizations }, "org-b")
    expect(r).toEqual({ kind: "switched", name: "Beta Client", persistence: "secure" })
    expect(JSON.parse(store.values.get("session")!)).toMatchObject({ orgId: "org-b", environment: "staging", accessToken: "access" })
  })

  it("the same workspace is a no-op", async () => {
    const keeper = createSessionKeeper(nativeStore())
    await keeper.save(session)
    expect(await switchWorkspace(keeper, { organizations: me.organizations }, "org-a")).toEqual({ kind: "unchanged" })
  })
})

describe("App workspace switch", () => {
  let root: Root
  let host: HTMLDivElement
  const seen: { path: string; org: string | null }[] = []

  beforeEach(() => {
    localStorage.clear()
    seen.length = 0
    host = document.createElement("div")
    document.body.append(host)
    root = createRoot(host)
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      const path = new URL(url).pathname + new URL(url).search
      const org = new Headers(init.headers).get("x-org-id")
      seen.push({ path, org })
      if (path === "/api/auth/me") return Response.json(me)
      if (path.startsWith("/api/approvals")) return Response.json({ approvals: [] })
      return Response.json({})
    }))
  })
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals() })

  const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })

  it("shows Core's workspaces, and after a switch every request carries the new workspace", async () => {
    const store = nativeStore(JSON.stringify(session))
    const keeper = createSessionKeeper(store)
    await act(async () => root.render(<App keeper={keeper} openWeb={async () => true} listenForLinks={() => () => {}} />))
    await flush(); await flush()
    const select = host.querySelector("#workspace-select") as HTMLSelectElement
    expect([...select.options].map((o) => o.textContent)).toEqual(["Acme", "Beta Client"])
    expect(seen.filter((s) => s.path.startsWith("/api/approvals")).every((s) => s.org === "org-a")).toBe(true)

    seen.length = 0
    await act(async () => {
      select.value = "org-b"
      select.dispatchEvent(new Event("change", { bubbles: true }))
    })
    await flush(); await flush()
    expect(keeper.get()!.orgId).toBe("org-b")
    expect(host.textContent).toContain("Now in Beta Client.")
    const after = seen.filter((s) => s.path.startsWith("/api/approvals"))
    expect(after.length).toBeGreaterThan(0)
    expect(after.every((s) => s.org === "org-b")).toBe(true)
    // Core is asked again who the person is, from inside the new workspace.
    expect(seen.some((s) => s.path === "/api/auth/me" && s.org === "org-b")).toBe(true)
  })

  it("drops the old workspace's approvals at once, before the new workspace answers", async () => {
    let releaseB: () => void = () => {}
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      const path = new URL(url).pathname + new URL(url).search
      const org = new Headers(init.headers).get("x-org-id")
      if (path === "/api/auth/me") return Response.json(me)
      if (path.startsWith("/api/approvals") && org === "org-b") {
        await new Promise<void>((r) => { releaseB = r })
        return Response.json({ approvals: [] })
      }
      if (path === "/api/approvals") return Response.json({ approvals: [{ id: "ap-a", title: "Acme-only refund", status: "pending" }] })
      return Response.json({ approvals: [] })
    }))
    const keeper = createSessionKeeper(nativeStore(JSON.stringify(session)))
    await act(async () => root.render(<App keeper={keeper} openWeb={async () => true} listenForLinks={() => () => {}} />))
    await flush(); await flush()
    expect(host.textContent).toContain("Acme-only refund")
    const select = host.querySelector("#workspace-select") as HTMLSelectElement
    await act(async () => {
      select.value = "org-b"
      select.dispatchEvent(new Event("change", { bubbles: true }))
    })
    await flush()
    expect(host.textContent).not.toContain("Acme-only refund")
    releaseB()
    await flush()
  })

  it("with a single workspace, names it and offers no picker", async () => {
    me.organizations = [me.organizations[0]]
    const keeper = createSessionKeeper(nativeStore(JSON.stringify(session)))
    await act(async () => root.render(<App keeper={keeper} openWeb={async () => true} listenForLinks={() => () => {}} />))
    await flush(); await flush()
    expect(host.querySelector("#workspace-select")).toBeNull()
    // The letter tile is decoration (hidden from screen readers); the name is what is announced.
    expect(host.querySelector(".workspace .ws-name")!.textContent).toBe("Acme")
    expect(host.querySelector(".workspace .ws")!.getAttribute("aria-hidden")).toBe("true")
  })
})
