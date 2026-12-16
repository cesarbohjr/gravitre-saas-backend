import { describe, expect, it } from "vitest"
import { CONNECTOR_CATALOG, isManagedConnectorVendor, isShippedConnector } from "@/lib/connectors"

function catalogEntry(vendor: string) {
  const entries = CONNECTOR_CATALOG.filter((entry) => entry.vendorKey === vendor)
  expect(entries).toHaveLength(1)
  return entries[0]
}

describe("catalog dependency authentication coverage", () => {
  it.each([
    ["freshservice", "oauth", "oauth2", true],
    ["gong", "oauth", "oauth2", true],
    ["hibob", "oauth", "oauth2", true],
    ["cal_com", "apiKey", "api_key", true],
  ] as const)("%s exposes the registered managed credential path", (vendor, authType, model, shipped) => {
    const entry = catalogEntry(vendor)
    expect(entry.authType).toBe(authType)
    expect(entry.credentialModel).toBe(model)
    expect(isManagedConnectorVendor(vendor)).toBe(true)
    expect(isShippedConnector(entry)).toBe(shipped)
  })

  it.each(["gong", "hibob"])("%s allows account authorization while workflow actions are pending", (vendor) => {
    const entry = catalogEntry(vendor)
    expect(entry.oauthReady).toBe(true)
    expect(entry.shipped).toBe(false)
  })

  it.each(["bamboohr", "greenhouse", "ahrefs"])("%s keeps its working native read path", (vendor) => {
    const entry = catalogEntry(vendor)
    expect(entry.authType).toBe("apiKey")
    expect(entry.credentialModel).toBe("api_key")
    expect(isManagedConnectorVendor(vendor)).toBe(false)
    expect(isShippedConnector(entry)).toBe(true)
  })

  it.each([
    ["linear", "oauth2"], ["gitlab", "oauth2"], ["shopify", "oauth2_custom"],
    ["paypal", "oauth2"], ["meta_marketing", "oauth2"],
  ] as const)("%s stays discoverable with the native definition and an unqualified sign-in", (vendor, model) => {
    const entry = catalogEntry(vendor)
    expect(entry.authType).toBe("oauth")
    expect(entry.credentialModel).toBe(model)
    expect(entry.oauthReady).not.toBe(true)
    expect(isShippedConnector(entry)).toBe(false)
    expect(isManagedConnectorVendor(vendor)).toBe(false)
  })

  it("keeps native Slack, Google and Clio separate from managed authorization", () => {
    for (const vendor of ["slack", "google_ads", "google_analytics", "clio"]) {
      catalogEntry(vendor)
      expect(isManagedConnectorVendor(vendor)).toBe(false)
    }
  })

  it("keeps Ahrefs customer subscription ownership explicit", () => {
    expect(catalogEntry("ahrefs").authMode).toBe("byo_required")
  })
})
