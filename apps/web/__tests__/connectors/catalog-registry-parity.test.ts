import { describe, expect, it } from "vitest"
import { CONNECTOR_CATALOG, isManagedConnectorVendor, isShippedConnector } from "../../lib/connectors"

describe("connector picker catalog and authorization", () => {
  it.each(["ahrefs", "bamboohr", "greenhouse"])("keeps %s on its existing native credential path", (key) => {
    const rows = CONNECTOR_CATALOG.filter((row) => row.vendorKey === key)
    expect(rows).toHaveLength(1)
    expect(rows[0].credentialModel).toBe("api_key")
    expect(isShippedConnector(rows[0])).toBe(true)
    expect(isManagedConnectorVendor(key)).toBe(false)
  })

  it.each(["linear", "gitlab", "shopify", "paypal", "meta_marketing"])(
    "keeps %s discoverable without advertising unqualified sign-in",
    (key) => {
      const rows = CONNECTOR_CATALOG.filter((row) => row.vendorKey === key)
      expect(rows).toHaveLength(1)
      expect(rows[0].authType).toBe("oauth")
      expect(isShippedConnector(rows[0])).toBe(false)
      expect(isManagedConnectorVendor(key)).toBe(false)
    },
  )

  it("keeps Freshservice on the managed path", () => {
    const rows = CONNECTOR_CATALOG.filter((row) => row.vendorKey === "freshservice")
    expect(rows).toHaveLength(1)
    expect(isShippedConnector(rows[0])).toBe(true)
    expect(isManagedConnectorVendor("freshservice")).toBe(true)
  })
})
