// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"

const swr = vi.hoisted(() => ({ healthError: true }))
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock("next/link", () => ({ default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a> }))
vi.mock("@/components/agents/overlays/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), message: vi.fn() } }))
vi.mock("@/lib/api", () => ({ enterpriseApi: {}, workflowsApi: {} }))
vi.mock("@/components/enterprise/apply-suggestion-result-sheet", () => ({ ApplySuggestionResultSheet: () => null }))
vi.mock("swr", () => ({
  default: (key: string) => {
    const mutate = vi.fn()
    if (key === "enterprise-integration-health") {
      return swr.healthError ? { data: undefined, error: new Error("down"), isLoading: false, mutate } : { data: undefined, isLoading: true, mutate }
    }
    if (key === "enterprise-integration-health-history") return { data: { snapshots: [] }, mutate }
    if (key === "enterprise-integration-suggestions") return { data: { suggestions: [] }, mutate }
    return { data: { alerts: [] }, mutate }
  },
}))
import { EnterpriseCommandCenter } from "@/components/settings/enterprise-command-center"

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
let root: Root | undefined
let container: HTMLDivElement
afterEach(async () => {
  if (root) await act(async () => root?.unmount())
  root = undefined
  container?.remove()
})
async function render() {
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
  await act(async () => root?.render(<EnterpriseCommandCenter />))
}
function activeRisksCard() {
  const heading = [...document.querySelectorAll("h3")].find((node) => node.textContent === "Active risks")
  return heading?.closest("section")
}

describe("enterprise command center", () => {
  it("stops loading the active risks card when integration health fails", async () => {
    swr.healthError = true
    await render()
    const card = activeRisksCard()
    expect(card?.textContent).toContain("No risks until health loads.")
    expect(card?.querySelector('[role="status"]')).toBeNull()
  })

  it("keeps the loading state while integration health is still loading", async () => {
    swr.healthError = false
    await render()
    expect(activeRisksCard()?.querySelector('[role="status"]')).toBeTruthy()
  })
})
