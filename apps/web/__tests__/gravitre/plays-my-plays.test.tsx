// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { SHOT_FIXTURES } from "@/lib/e2e-shot-fixtures"

const state = vi.hoisted(() => ({
  push: vi.fn(),
  narrow: false,
  entries: {} as Record<string, { data?: unknown; error?: Error; isLoading?: boolean }>,
}))
vi.mock("swr", () => ({
  default: (key: unknown) => ({ ...(typeof key === "string" ? state.entries[key] : {}), mutate: vi.fn() }),
}))
vi.mock("@/lib/fetcher", () => ({ apiFetch: vi.fn(), fetcher: vi.fn() }))
vi.mock("@/lib/api", () => ({ playsApi: { impact: vi.fn(), outcomes: vi.fn() } }))
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: state.push, replace: vi.fn() }) }))
vi.mock("@/components/gravitre/app-shell", () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))
vi.mock("@/components/plays/top-recommendations", () => ({ TopRecommendations: () => <div data-top /> }))
vi.mock("@/components/intelligence/ask-gravitre-summon-button", () => ({ AskGravitreSummonButton: () => null }))
vi.mock("@/components/gravitre/ai-workspace-provider", () => ({ usePublishGravitreAISelection: () => undefined }))
vi.mock("@/components/dashboard/art/dashboard-art", () => ({ PlaysArt: () => null }))
vi.mock("@/components/gravitre/provider-logo", () => ({ ProviderLogo: () => null }))
vi.mock("@/components/agents/overlays/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

import PlaysPage from "@/app/(app)/plays/page"
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const plays = SHOT_FIXTURES["/api/plays"] as { plays: Array<{ play: { key: string; name: string } }> }
const first = plays.plays.find((p) => p.play.key === "pipeline_recovery")!

let root: Root
let host: HTMLDivElement
beforeEach(() => {
  state.push.mockReset()
  state.narrow = false
  window.history.replaceState(null, "", "/plays?tab=mine")
  window.matchMedia = ((q: string) => ({ matches: state.narrow && q.includes("max-width: 1023px") })) as unknown as typeof window.matchMedia
  state.entries = {
    "/api/plays": { data: { plays: plays.plays, count: plays.plays.length } },
    "/api/plays/impact": { data: { plays: [{ playKey: "pipeline_recovery", verifiedSuccessCount: 6 }] } },
    "play-latest:default:pipeline_recovery": {
      data: {
        outcomes: [
          { id: "o1", created_at: "2026-12-01T10:00:00Z", metadata: { verification_state: "VERIFIED SUCCESS", metric_key: "pipeline_recovered", delta_value: 184000, currency: "USD" } },
          { id: "o2", created_at: "2026-12-02T10:00:00Z", metadata: { verification_state: "ACTIONED", metric_key: "pipeline_recovered", delta_value: 5000 } },
          { id: "o3", created_at: "2026-12-03T10:00:00Z", metadata: { verification_state: "RECOMMENDED" } },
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
})
const render = () => act(() => root.render(<PlaysPage />))

describe("My plays", () => {
  it("explains authority once instead of repeating the tab counts in cards", () => {
    render()
    expect(host.querySelector("details.pl-howauth summary")?.textContent).toContain("How authority works")
    expect(host.querySelector(".pl-lvls")).toBeNull()
  })

  it("leads the selected play with its action and labels rungs by where the play is", () => {
    render()
    const side = host.querySelector("aside.pl-side")!
    expect(side.querySelector("h3")?.textContent).toBe(first.play.name)
    const act = side.querySelector(".pl-side-act")!
    expect(side.firstElementChild?.nextElementSibling?.nextElementSibling?.nextElementSibling).toBe(act)
    const rungs = Array.from(side.querySelectorAll(".au-rung span")).map((n) => n.textContent)
    expect(rungs).not.toContain("Earned")
    expect(rungs).toContain("Current")
  })

  it("lists only results Core recorded, with a value only on the verified one", () => {
    render()
    const items = Array.from(host.querySelectorAll(".pl-latest li"))
    expect(items.map((li) => li.getAttribute("data-kind"))).toEqual(["awaiting", "verified"])
    expect(items[0].textContent).not.toContain("5,000")
    expect(items[1].querySelector(".pl-latest-badge")?.textContent).toBe("Verified +$184K")
  })

  it("says so when a play has no results, without calling a run a result", () => {
    state.entries["play-latest:default:pipeline_recovery"] = { data: { outcomes: [] } }
    render()
    expect(host.querySelector(".pl-latest-note")?.textContent).toContain("A finished run isn't a result")
  })

  it("opens a play's own page on narrow screens instead of a stacked panel", () => {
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
    expect(host.querySelector("aside.pl-side h3")?.textContent).toBe(button.querySelector(".pl-name")?.textContent)
  })
})
