// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { SHOT_FIXTURES } from "@/lib/e2e-shot-fixtures"

const ORG = "00000000-0000-4000-8000-000000000001"
const IDENTITY = { userId: "user-1", workspace: JSON.stringify([ORG, "production"]), key: "user-1|ws-a" }
const OUTCOMES = "/api/plays/pipeline_recovery/outcomes"

const state = vi.hoisted(() => ({
  push: vi.fn(),
  narrow: false,
  current: true,
  identity: null as null | { userId: string; workspace: string; key: string },
  keys: [] as unknown[],
  entries: {} as Record<string, { data?: unknown; error?: Error; isLoading?: boolean }>,
  apiFetch: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
}))
vi.mock("swr", () => ({
  default: (key: unknown) => {
    state.keys.push(key)
    const name = Array.isArray(key) ? String(key[0]) : null
    return { ...(name ? state.entries[name] : {}), mutate: vi.fn(async () => undefined) }
  },
}))
vi.mock("@/lib/fetcher", () => ({ apiFetch: state.apiFetch, fetcher: vi.fn() }))
vi.mock("@/lib/use-approval-workspace", () => ({
  useApprovalWorkspace: () => ({ identity: state.identity, loading: false }),
  useActiveWorkspaceScope: (identity: unknown) => ({
    scope: identity ? { orgId: ORG, environment: "production", isCurrent: () => state.current } : undefined,
  }),
}))
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: state.push, replace: vi.fn() }) }))
vi.mock("@/components/gravitre/app-shell", () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))
vi.mock("@/components/intelligence/ask-gravitre-summon-button", () => ({ AskGravitreSummonButton: () => null }))
vi.mock("@/components/gravitre/ai-workspace-provider", () => ({ usePublishGravitreAISelection: () => undefined }))
vi.mock("@/components/dashboard/art/dashboard-art", () => ({ PlaysArt: () => null }))
vi.mock("@/components/gravitre/provider-logo", () => ({ ProviderLogo: () => null }))
vi.mock("@/components/agents/overlays/toast", () => ({ toast: state.toast }))

import PlaysPage from "@/app/(app)/plays/page"
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const plays = SHOT_FIXTURES["/api/plays"] as { plays: Array<{ play: { key: string; name: string } }> }
const first = plays.plays.find((p) => p.play.key === "pipeline_recovery")!

let root: Root
let host: HTMLDivElement
beforeEach(() => {
  state.push.mockReset()
  state.apiFetch.mockReset()
  state.toast.success.mockReset()
  state.toast.error.mockReset()
  state.narrow = false
  state.current = true
  state.identity = IDENTITY
  state.keys = []
  window.history.replaceState(null, "", "/plays")
  window.matchMedia = ((q: string) => ({ matches: state.narrow && q.includes("max-width: 1023px") })) as unknown as typeof window.matchMedia
  state.entries = {
    "/api/plays": { data: { plays: plays.plays, count: plays.plays.length } },
    "/api/plays/impact": { data: { plays: [{ playKey: "pipeline_recovery", verifiedSuccessCount: 6 }] } },
    [OUTCOMES]: {
      data: {
        truthRule: "",
        outcomes: [
          { id: "o1", created_at: "2026-12-01T10:00:00Z", metadata: { verification_state: "VERIFIED SUCCESS", metric_key: "pipeline_recovered", delta_value: 184000, currency: "USD" } },
          { id: "o2", created_at: "2026-12-02T10:00:00Z", metadata: { verification_state: "ACTIONED", metric_key: "pipeline_recovered", delta_value: 5000 } },
          { id: "o3", created_at: "2026-12-03T10:00:00Z", metadata: { verification_state: "VERIFIED FAILURE", metric_key: "reply_rate", delta_value: 0 } },
          { id: "o4", created_at: "2026-11-01T10:00:00Z", metadata: { verification_state: "INCONCLUSIVE", metric_key: "reply_rate" } },
        ],
      },
    },
  }
  host = document.createElement("div")
  document.body.appendChild(host)
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  document.body.innerHTML = ""
})
const render = () => act(() => root.render(<PlaysPage />))
const side = () => host.querySelector("aside.pl-side")!

function confirmButton(label: string): HTMLButtonElement {
  const match = Array.from(document.querySelectorAll<HTMLButtonElement>("[role=alertdialog] button")).find((b) => b.textContent === label)
  if (!match) throw new Error(`no ${label} button`)
  return match
}

async function grantAct() {
  const grant = side().querySelector<HTMLButtonElement>(".pl-side-act button")!
  expect(grant.textContent).toBe("Turn on Act with approval")
  act(() => grant.click())
  await act(async () => {
    confirmButton("Turn on Act with approval").click()
  })
}

function saved(row: Record<string, unknown>) {
  return { ok: true, status: 200, json: async () => ({ installation: row }) }
}

describe("My plays: workspace scope", () => {
  it("reads nothing until a workspace is active", () => {
    state.identity = null
    render()
    expect(host.textContent).toContain("Select a workspace and sign in to view plays.")
    expect(state.keys).toEqual([])
  })

  it("keys every read by the active workspace", () => {
    render()
    const names = state.keys.filter(Array.isArray).map((key) => [key[0], key[1]])
    expect(names).toContainEqual(["/api/plays", IDENTITY.key])
    expect(names).toContainEqual(["/api/plays/impact", IDENTITY.key])
    expect(names).toContainEqual([OUTCOMES, IDENTITY.key])
    expect(state.keys.filter((key) => typeof key === "string")).toEqual([])
  })

  it("grants authority in the active workspace and confirms what was saved", async () => {
    state.apiFetch.mockResolvedValue(
      saved({ id: "11111111-1111-4111-8111-111111111111", orgId: ORG, environmentName: "production", playKey: "pipeline_recovery", operatingMode: "ACT WITH APPROVAL", status: "ready" }),
    )
    render()
    await grantAct()
    expect(state.apiFetch).toHaveBeenCalledTimes(1)
    const [url, init] = state.apiFetch.mock.calls[0]
    expect(url).toBe("/api/plays/pipeline_recovery/installation")
    expect(init.method).toBe("PUT")
    expect(init.workspaceScope).toMatchObject({ orgId: ORG, environment: "production" })
    expect(JSON.parse(init.body)).toMatchObject({ operatingMode: "ACT WITH APPROVAL" })
    expect(state.toast.success).toHaveBeenCalledTimes(1)
  })

  it("refuses a saved set-up from another workspace", async () => {
    state.apiFetch.mockResolvedValue(
      saved({ id: "11111111-1111-4111-8111-111111111111", orgId: "00000000-0000-4000-8000-000000000999", environmentName: "production", playKey: "pipeline_recovery", operatingMode: "ACT WITH APPROVAL", status: "ready" }),
    )
    render()
    await grantAct()
    expect(state.toast.success).not.toHaveBeenCalled()
    expect(state.toast.error).toHaveBeenCalledWith("Play setup does not match this workspace.")
  })

  it("refuses a save that didn't take the mode asked for", async () => {
    state.apiFetch.mockResolvedValue(
      saved({ id: "11111111-1111-4111-8111-111111111111", orgId: ORG, environmentName: "production", playKey: "pipeline_recovery", operatingMode: "RECOMMEND", status: "ready" }),
    )
    render()
    await grantAct()
    expect(state.toast.success).not.toHaveBeenCalled()
    expect(state.toast.error.mock.calls[0][0]).toMatch(/couldn't be confirmed/)
  })

  it("sends nothing once the workspace has changed", async () => {
    render()
    state.current = false
    await grantAct()
    expect(state.apiFetch).not.toHaveBeenCalled()
  })
})

describe("My plays: layout", () => {
  it("explains authority once instead of repeating the tab counts in cards", () => {
    render()
    expect(host.querySelector("details.pl-howauth summary")?.textContent).toContain("What each level can do")
    expect(host.querySelector(".pl-lvls")).toBeNull()
  })

  it("leads the selected play with its action and labels rungs by where the play is", () => {
    render()
    expect(side().querySelector("h3")?.textContent).toBe(first.play.name)
    const children = Array.from(side().children)
    expect(children.indexOf(side().querySelector(".pl-side-act")!)).toBeLessThan(children.indexOf(side().querySelector(".au-ladder")!))
    const rungs = Array.from(side().querySelectorAll(".au-rung span")).map((n) => n.textContent)
    expect(rungs).toEqual(["Included", "Current", "Available"])
  })

  it("opens a play's own page on narrow screens, once per click", () => {
    state.narrow = true
    render()
    const button = host.querySelectorAll<HTMLButtonElement>(".pl-namebtn")[1]
    act(() => button.click())
    expect(state.push).toHaveBeenCalledTimes(1)
    expect(state.push.mock.calls[0][0]).toMatch(/^\/plays\//)
  })

  it("selects in place on wide screens", () => {
    render()
    const button = host.querySelectorAll<HTMLButtonElement>(".pl-namebtn")[1]
    act(() => button.click())
    expect(state.push).not.toHaveBeenCalled()
    expect(side().querySelector("h3")?.textContent).toBe(button.querySelector(".pl-name")?.textContent)
  })
})

describe("My plays: Play history", () => {
  it("is labelled as the play's own history, never as a goal's results", () => {
    render()
    const section = side().querySelector("section.pl-latest")!
    expect(section.querySelector(".au-eyebrow")?.textContent).toBe("Results")
    expect(section.textContent).toContain("Only results linked to a goal count toward it.")
    expect(section.textContent).not.toMatch(/goal result|goal progress/i)
  })

  it("puts a value only on a verified success, newest first", () => {
    render()
    const items = Array.from(side().querySelectorAll(".pl-latest li"))
    expect(items.map((li) => li.getAttribute("data-state"))).toEqual(["verified_failure", "awaiting_verification", "verified_success"])
    expect(items[0].querySelector(".pl-latest-badge")?.textContent).toBe("Verified · unsuccessful")
    expect(items[0].querySelector("b")).toBeNull()
    expect(items[1].textContent).not.toContain("5,000")
    expect(items[2].querySelector("b")?.textContent).toBe(" +$184K")
    expect(host.textContent).not.toMatch(/no change/i)
    expect(items[2].querySelector("a")?.getAttribute("href")).toBe("/plays/pipeline_recovery/results/o1")
  })

  it("says so when a play has no results, without calling a run a result", () => {
    state.entries[OUTCOMES] = { data: { outcomes: [], truthRule: "" } }
    render()
    expect(side().querySelector(".pl-latest")?.textContent).toContain("A finished run counts as a result once the connected app confirms it.")
  })

  it("names a read failure as a failure", () => {
    state.entries[OUTCOMES] = { error: new Error("boom") }
    render()
    expect(side().querySelector(".pl-latest [role=alert]")?.textContent).toContain("Couldn't load this play's results")
  })
})

describe("Plays tabs", () => {
  const tab = (name: string) => Array.from(host.querySelectorAll<HTMLButtonElement>("[role=tab].pl-ptab")).find((b) => b.textContent?.trim() === name)!

  it("opens on My plays and keeps Top recommendations one tab away", () => {
    render()
    expect(tab("My plays").getAttribute("aria-selected")).toBe("true")
    expect(host.querySelector("#plays-panel-mine")).not.toBeNull()
    expect(host.querySelector("#plays-panel-recommended")).toBeNull()
  })

  it("opens Top recommendations from the URL, scoped to the workspace, and a hero stat returns to My plays", () => {
    window.history.replaceState(null, "", "/plays?tab=recommended")
    render()
    expect(tab("Top recommendations").getAttribute("aria-selected")).toBe("true")
    expect(host.querySelector("#plays-panel-recommended section.tr")).not.toBeNull()
    expect(state.keys.filter(Array.isArray).map((k) => [k[0], k[1]])).toContainEqual(["play-recommendations", IDENTITY.key])
    const acting = Array.from(host.querySelectorAll<HTMLButtonElement>(".ov-stat")).find((b) => b.textContent?.includes("Acting"))!
    act(() => acting.click())
    expect(tab("My plays").getAttribute("aria-selected")).toBe("true")
    expect(window.location.search).toBe("")
  })
})
