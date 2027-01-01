import { describe, expect, it } from "vitest"
import { deriveConnectorAttention, type OperatingConnector } from "@/components/connectors/connector-operating"

const unsure = { configured: true, authenticated: false, tokenValid: false, scopesValid: false, healthy: false }
const connector = (over: Record<string, unknown>) =>
  ({ id: "c", name: "Slack", status: "connected", authType: "oauth", ...over }) as unknown as OperatingConnector

describe("a connection that couldn't be checked", () => {
  it.each([{ availability: { ...unsure, blockingReason: "unreachable" } }, { authStatus: "unreachable", availability: unsure }])("isn't shown as signed out", (over) => {
    const found = deriveConnectorAttention(connector(over))
    expect([found?.kind, found?.action, found?.actionLabel]).toEqual(["failing", "test", "Check again"])
    expect(`${found?.problem} ${found?.evidence}`).not.toMatch(/isn’t signed in|expired/)
  })

  it("still asks for a sign-in when one is missing", () => {
    expect(deriveConnectorAttention(connector({ authStatus: "pending_auth", availability: unsure }))?.actionLabel).toBe("Sign in")
  })
})
