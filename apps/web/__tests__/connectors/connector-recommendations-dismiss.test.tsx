// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { SWRConfig } from "swr"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({
  getIntegrationSuggestions: vi.fn(),
  dismissIntegrationSuggestion: vi.fn(),
  toastError: vi.fn(),
  revalidateOrgRole: vi.fn(async () => undefined),
}))

vi.mock("framer-motion", () => ({
  motion: { div: ({ children, className }: { children: React.ReactNode; className?: string }) => <div className={className}>{children}</div> },
}))
vi.mock("@/lib/use-org-admin", () => ({ revalidateOrgRole: mocks.revalidateOrgRole }))
vi.mock("@/lib/api", () => ({
  ApiRequestError: class ApiRequestError extends Error {
    constructor(message: string, public status: number, public payload: unknown) {
      super(message)
    }
  },
  enterpriseApi: {
    getIntegrationSuggestions: mocks.getIntegrationSuggestions,
    dismissIntegrationSuggestion: mocks.dismissIntegrationSuggestion,
  },
}))
vi.mock("@/components/agents/overlays/toast", () => ({
  toast: { error: mocks.toastError, success: vi.fn(), message: vi.fn() },
}))

import { ConnectorRecommendations } from "@/components/connectors/connector-recommendations"
import { ApiRequestError } from "@/lib/api"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const suggestion = {
  id: "sug-1",
  suggestionType: "connect_connector",
  connectorType: "slack",
  title: "Connect Slack",
  message: "Your team mentions Slack often.",
  confidence: 0.8,
  priority: 1,
}

let root: Root | null = null
let host: HTMLDivElement | null = null

async function flush() {
  for (let i = 0; i < 5; i++) {
    await act(async () => {
      await new Promise((r) => setTimeout(r, 0))
    })
  }
}

async function mount(canDismiss?: boolean) {
  host = document.createElement("div")
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => {
    root!.render(
      <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}>
        <ConnectorRecommendations canDismiss={canDismiss} />
      </SWRConfig>,
    )
  })
  await flush()
  return host
}

const dismissButton = () => host?.querySelector('button[aria-label="Dismiss Connect Slack"]') as HTMLButtonElement | null

describe("ConnectorRecommendations dismiss (admin only in Core)", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getIntegrationSuggestions.mockResolvedValue({ suggestions: [suggestion] })
  })
  afterEach(() => {
    act(() => root?.unmount())
    host?.remove()
    root = null
    host = null
  })

  it("does not offer dismiss to members", async () => {
    const el = await mount()
    expect(el.textContent).toContain("Connect Slack")
    expect(dismissButton()).toBeNull()
    expect(mocks.dismissIntegrationSuggestion).not.toHaveBeenCalled()
  })

  it("lets admins dismiss", async () => {
    mocks.dismissIntegrationSuggestion.mockResolvedValue({ suggestion: { ...suggestion, status: "dismissed" } })
    const el = await mount(true)
    await act(async () => dismissButton()!.click())
    await flush()
    expect(mocks.dismissIntegrationSuggestion).toHaveBeenCalledWith("sug-1")
    expect(el.textContent).not.toContain("Connect Slack")
    expect(mocks.toastError).not.toHaveBeenCalled()
  })

  it("says so and restores the card when the dismiss fails", async () => {
    mocks.dismissIntegrationSuggestion.mockRejectedValue(new ApiRequestError("Server error", 500, {}))
    const el = await mount(true)
    await act(async () => dismissButton()!.click())
    await flush()
    expect(mocks.toastError).toHaveBeenCalledWith("Could not dismiss the recommendation")
    expect(el.textContent).toContain("Connect Slack")
    expect(mocks.dismissIntegrationSuggestion).toHaveBeenCalledTimes(1)
    expect(mocks.revalidateOrgRole).not.toHaveBeenCalled()
  })

  it("names a lost admin role when Core refuses with 403, re-reads the role and does not retry", async () => {
    mocks.dismissIntegrationSuggestion.mockRejectedValue(new ApiRequestError("Admin role required", 403, {}))
    const el = await mount(true)
    await act(async () => dismissButton()!.click())
    await flush()
    expect(mocks.toastError).toHaveBeenCalledWith(
      "Only workspace admins can dismiss recommendations. Your access may have changed.",
    )
    expect(mocks.revalidateOrgRole).toHaveBeenCalledTimes(1)
    expect(el.textContent).toContain("Connect Slack")
    expect(mocks.dismissIntegrationSuggestion).toHaveBeenCalledTimes(1)
  })
})
