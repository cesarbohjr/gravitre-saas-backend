// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest"

const api = vi.hoisted(() => ({
  managedCatalog: vi.fn(),
  reconnectOAuth: vi.fn(),
}))
const managed = vi.hoisted(() => ({ openManagedConnector: vi.fn() }))

vi.mock("@/lib/api", () => ({ connectorsApi: api }))
vi.mock("@/components/connectors/overlays/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock("@/lib/managed-connector-auth", async () => {
  const actual = await vi.importActual<typeof import("@/lib/managed-connector-auth")>("@/lib/managed-connector-auth")
  return { ...actual, openManagedConnector: managed.openManagedConnector }
})

import { reconnectConnector } from "@/components/connectors/redesign/reconnect"
import { MANAGED_OAUTH_FALLBACK_VENDOR_KEYS } from "@/lib/connectors"

const CH65 = ["ahrefs", "linear", "gitlab", "meta_marketing"] as const
const HELD = ["bamboohr", "greenhouse", "paypal", "shopify"] as const

function catalog(vendor: string, available = true) {
  return { configured: true, connectors: [{ vendor, available }] }
}

describe("managed OAuth fallback on reconnect (CH-65)", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.reconnectOAuth.mockResolvedValue({ authorizationUrl: "https://example.invalid/native" })
    managed.openManagedConnector.mockResolvedValue(true)
    Object.defineProperty(window, "location", { value: { assign: vi.fn() }, writable: true })
  })

  it("lists the four approved connectors and none of the held ones", () => {
    for (const vendor of CH65) expect(MANAGED_OAUTH_FALLBACK_VENDOR_KEYS.has(vendor)).toBe(true)
    for (const vendor of HELD) expect(MANAGED_OAUTH_FALLBACK_VENDOR_KEYS.has(vendor)).toBe(false)
  })

  it.each(CH65)("%s: an expired sign-in uses managed OAuth when the catalog offers it", async (vendor) => {
    api.managedCatalog.mockResolvedValue(catalog(vendor))
    await reconnectConnector({ id: "c1", name: "Mine", type: vendor, vendorKey: vendor, authStatus: "auth_expired" })
    expect(managed.openManagedConnector).toHaveBeenCalledWith(vendor, { name: "Mine", connectorId: "c1" })
    expect(api.reconnectOAuth).not.toHaveBeenCalled()
  })

  it.each(CH65)("%s: stays native when the catalog does not offer it", async (vendor) => {
    api.managedCatalog.mockResolvedValue(catalog(vendor, false))
    await reconnectConnector({ id: "c1", name: "Mine", type: vendor, vendorKey: vendor, authStatus: "auth_expired" })
    expect(managed.openManagedConnector).not.toHaveBeenCalled()
    expect(api.reconnectOAuth).toHaveBeenCalledOnce()
  })

  it.each(CH65)("%s: a connector that has not expired reconnects natively without asking the catalog", async (vendor) => {
    await reconnectConnector({ id: "c1", name: "Mine", type: vendor, vendorKey: vendor, authStatus: "connected" })
    expect(api.managedCatalog).not.toHaveBeenCalled()
    expect(managed.openManagedConnector).not.toHaveBeenCalled()
    expect(api.reconnectOAuth).toHaveBeenCalledOnce()
  })
})
