import { beforeEach, afterEach, describe, expect, it, vi } from "vitest"
import { waitForManagedConnection, openManagedConnector, enterCredentialInHostedUI, HOSTED_CREDENTIAL_ENTRY } from "@/lib/managed-connector-auth"
import { connectorsApi } from "@/lib/api"
import { CONNECTOR_CATALOG, connectorVendorKey, isManagedConnectorVendor, isOAuthVendorKey } from "@/lib/connectors"
import managedConnectorRegistry from "@/lib/managed-connectors.json"

const ui = vi.hoisted(() => ({ auth: vi.fn(), reconnect: vi.fn(), show: vi.fn(), options: vi.fn(), openConnectUI: vi.fn(), close: vi.fn() }))
vi.mock("@/lib/api", () => ({ connectorsApi: { managedCatalog: vi.fn(), startManagedAuth: vi.fn(), managedAuthStatus: vi.fn() } }))
vi.mock("@nangohq/frontend", () => ({ default: class {
  constructor(options: unknown) { ui.options(options) }
  auth = ui.auth
  reconnect = ui.reconnect
  openConnectUI = ui.openConnectUI
} }))
vi.mock("@/lib/managed-oauth-dialog", () => ({ showManagedOAuthDialog: ui.show }))

beforeEach(() => { vi.clearAllMocks(); ui.auth.mockResolvedValue({}); ui.reconnect.mockResolvedValue({}) })
afterEach(() => { vi.useRealTimers() })

it("maps every managed display name without changing native auth", () => {
  const managed = CONNECTOR_CATALOG.filter((c) => isManagedConnectorVendor(c.vendorKey))
  // Core checks the generated registry against its canonical definitions.
  // Here, independently verify that the picker projects every registered card once.
  expect(managed.map((row) => row.vendorKey).sort()).toEqual(
    managedConnectorRegistry.map((row) => row.vendorKey).sort(),
  )
  for (const c of managed) { expect(connectorVendorKey(c.type)).toBe(c.vendorKey); expect(isOAuthVendorKey(c.vendorKey)).toBe(true) }
  expect(isManagedConnectorVendor("HubSpot")).toBe(false)
})

it("does not treat an old active connection as successful reconnect", async () => {
  vi.useFakeTimers()
  vi.mocked(connectorsApi.managedAuthStatus).mockResolvedValueOnce({connected:true,status:"active",confirmedAttemptId:"old"})
    .mockResolvedValueOnce({connected:true,status:"active",confirmedAttemptId:"current"})
  const promise = waitForManagedConnection("c1","current")
  await vi.advanceTimersByTimeAsync(1000)
  await promise
  expect(connectorsApi.managedAuthStatus).toHaveBeenCalledTimes(2)
})

it("times out without claiming activation", async () => {
  vi.useFakeTimers()
  vi.mocked(connectorsApi.managedAuthStatus).mockResolvedValue({connected:false,status:"pending_auth"})
  const assertion = expect(waitForManagedConnection("c1","attempt")).rejects.toThrow("activation is still pending")
  await vi.advanceTimersByTimeAsync(30_000)
  await assertion
})

it("blocks before creating a session when server setup is missing", async () => {
  vi.mocked(connectorsApi.managedCatalog).mockResolvedValue({configured:false,connectors:[]})
  await expect(openManagedConnector("freshservice",{name:"desk"})).rejects.toThrow("administrator setup")
  expect(connectorsApi.startManagedAuth).not.toHaveBeenCalled()
})

describe("Gravitre headless OAuth", () => {
  beforeEach(() => {
    vi.mocked(connectorsApi.managedCatalog).mockResolvedValue({configured:true,connectors:[{vendor:"front",authMode:"OAUTH2",available:true,actions:[],support:"authorization_only"}]})
    vi.mocked(connectorsApi.startManagedAuth).mockResolvedValue({connectorId:"c1",sessionToken:"session",attemptId:"attempt",integrationId:"front",reconnect:false,connectionConfig:{}})
  })
  it("cancels without activating", async () => {
    ui.show.mockResolvedValue(false)
    expect(await openManagedConnector("front",{name:"inbox"})).toBe(false)
    expect(ui.auth).not.toHaveBeenCalled()
    expect(connectorsApi.managedAuthStatus).not.toHaveBeenCalled()
  })
  it("uses the scoped session and waits for the exact webhook attempt", async () => {
    vi.mocked(connectorsApi.managedAuthStatus).mockResolvedValue({connected:true,status:"active",confirmedAttemptId:"attempt"})
    ui.show.mockImplementation(async ({initialSession,authorize}) => { await authorize(initialSession); return true })
    expect(await openManagedConnector("front",{name:"inbox"})).toBe(true)
    expect(ui.options).toHaveBeenCalledWith({connectSessionToken:"session"})
    expect(ui.auth).toHaveBeenCalledWith("front",{params:{},detectClosedAuthWindow:true})
    expect(connectorsApi.managedAuthStatus).toHaveBeenCalledWith("c1")
  })
  it("uses reconnect instead of creating another grant", async () => {
    vi.mocked(connectorsApi.startManagedAuth).mockResolvedValue({connectorId:"c1",sessionToken:"session",attemptId:"attempt",integrationId:"front",reconnect:true,connectionConfig:{}})
    vi.mocked(connectorsApi.managedAuthStatus).mockResolvedValue({connected:true,status:"active",confirmedAttemptId:"attempt"})
    ui.show.mockImplementation(async ({initialSession,authorize}) => { await authorize(initialSession); return true })
    await openManagedConnector("front",{name:"inbox",connectorId:"c1"})
    expect(ui.reconnect).toHaveBeenCalledOnce()
    expect(ui.auth).not.toHaveBeenCalled()
  })
  it("never opens a credentials form for non-interactive auth (any BASIC provider but Freshservice)", async () => {
    vi.mocked(connectorsApi.managedCatalog).mockResolvedValue({configured:true,connectors:[{vendor:"bamboohr",authMode:"BASIC",available:true,actions:[],support:"actions_supported"}]})
    await expect(openManagedConnector("bamboohr",{name:"people"})).rejects.toThrow("Sign-in authorization is not available")
    expect(ui.show).not.toHaveBeenCalled()
    expect(connectorsApi.startManagedAuth).not.toHaveBeenCalled()
  })
})

it("blocks a provider with missing app setup even when the platform key is configured", async () => {
  vi.mocked(connectorsApi.managedCatalog).mockResolvedValue({configured:true,connectors:[
    {vendor:"freshservice",available:true,actions:[],support:"authorization_only"},
    {vendor:"okta",available:false,setupReason:"provider_credentials_required",actions:[],support:"actions_supported"},
  ]})
  await expect(openManagedConnector("okta",{name:"identity"})).rejects.toThrow("administrator setup")
  expect(connectorsApi.startManagedAuth).not.toHaveBeenCalled()
})

describe("Freshservice: hosted credential entry (Core's HOSTED_CREDENTIAL_ENTRY)", () => {
  const session = {connectorId:"c9",sessionToken:"fs-session",attemptId:"fs-attempt",integrationId:"freshservice",reconnect:false,connectionConfig:{subdomain:"acme"}}
  const field = {key:"subdomain",label:"Freshservice subdomain",required:true,pattern:"^[a-z0-9_-]+$",example:"subdomain"}
  beforeEach(() => {
    vi.mocked(connectorsApi.managedCatalog).mockResolvedValue({configured:true,connectors:[{vendor:"freshservice",authMode:"BASIC",available:true,inputFields:[field],actions:[],support:"actions_supported"}]})
    vi.mocked(connectorsApi.startManagedAuth).mockResolvedValue(session)
  })

  it("admits only Freshservice, the same list as Core", () => {
    expect([...HOSTED_CREDENTIAL_ENTRY]).toEqual(["freshservice"])
  })

  it("asks for the subdomain first, prepares Core's session with it, and opens Nango's hosted window instead of OAuth", async () => {
    vi.mocked(connectorsApi.managedAuthStatus).mockResolvedValue({connected:true,status:"active",confirmedAttemptId:"fs-attempt"})
    ui.openConnectUI.mockImplementation(({onEvent}) => { queueMicrotask(() => onEvent({type:"connect",payload:{}})); return {close:ui.close} })
    ui.show.mockImplementation(async ({fields,initialSession,prepare,authorize,hostedCredentialEntry,providerName}) => {
      expect(fields).toEqual([field])
      expect(initialSession).toBeUndefined()
      expect(hostedCredentialEntry).toBe(true)
      expect(providerName).toBe("Freshservice")
      await authorize(await prepare({subdomain:"acme"}))
      return true
    })
    expect(await openManagedConnector("freshservice",{name:"Service desk"})).toBe(true)
    expect(connectorsApi.startManagedAuth).toHaveBeenCalledWith("freshservice",{name:"Service desk",connectionConfig:{subdomain:"acme"}})
    expect(ui.options).toHaveBeenCalledWith({connectSessionToken:"fs-session"})
    expect(ui.openConnectUI).toHaveBeenCalledWith(expect.objectContaining({sessionToken:"fs-session"}))
    expect(ui.auth).not.toHaveBeenCalled()
    expect(ui.close).toHaveBeenCalled()
    expect(connectorsApi.managedAuthStatus).toHaveBeenCalledWith("c9")
  })

  it("Nango's connect event alone is not 'connected': it waits for Core's webhook for this exact attempt", async () => {
    // Real clock: the SDK is loaded by dynamic import, which a fake clock stalls. Two 1 s polls.
    vi.mocked(connectorsApi.managedAuthStatus).mockResolvedValueOnce({connected:true,status:"active",confirmedAttemptId:"earlier"})
      .mockResolvedValueOnce({connected:false,status:"pending_auth"})
      .mockResolvedValueOnce({connected:true,status:"active",confirmedAttemptId:"fs-attempt"})
    ui.openConnectUI.mockImplementation(({onEvent}) => { queueMicrotask(() => onEvent({type:"connect",payload:{}})); return {close:ui.close} })
    let outcome: boolean | undefined
    ui.show.mockImplementation(async ({prepare,authorize}) => { await authorize(await prepare({subdomain:"acme"})); return true })
    const run = openManagedConnector("freshservice",{name:"desk"}).then((value) => { outcome = value })
    await vi.waitFor(() => expect(connectorsApi.managedAuthStatus).toHaveBeenCalledTimes(2), {timeout: 3000})
    expect(outcome).toBeUndefined()
    await run
    expect(outcome).toBe(true)
    expect(connectorsApi.managedAuthStatus).toHaveBeenCalledTimes(3)
  }, 10_000)

  it("closing the hosted window cancels; an error there is a failure; neither polls Core", async () => {
    ui.openConnectUI.mockImplementationOnce(({onEvent}) => { queueMicrotask(() => onEvent({type:"close"})); return {close:ui.close} })
    await expect(enterCredentialInHostedUI({openConnectUI: ui.openConnectUI} as never, "t")).rejects.toEqual({type:"authorization_cancelled"})
    ui.openConnectUI.mockImplementationOnce(({onEvent}) => { queueMicrotask(() => onEvent({type:"error",payload:{errorType:"unknown_error",errorMessage:"bad key"}})); return {close:ui.close} })
    await expect(enterCredentialInHostedUI({openConnectUI: ui.openConnectUI} as never, "t")).rejects.toEqual({type:"hosted_entry_failed"})
    expect(connectorsApi.managedAuthStatus).not.toHaveBeenCalled()
  })

  it("events after the first outcome are ignored (a later close never turns success into cancel)", async () => {
    ui.openConnectUI.mockImplementationOnce(({onEvent}) => { queueMicrotask(() => { onEvent({type:"connect",payload:{}}); onEvent({type:"close"}) }); return {close:ui.close} })
    await expect(enterCredentialInHostedUI({openConnectUI: ui.openConnectUI} as never, "t")).resolves.toBeUndefined()
  })

  it("Freshservice reported with any other non-interactive mode is still refused", async () => {
    vi.mocked(connectorsApi.managedCatalog).mockResolvedValue({configured:true,connectors:[{vendor:"freshservice",authMode:"TWO_STEP",available:true,actions:[],support:"actions_supported"}]})
    await expect(openManagedConnector("freshservice",{name:"desk"})).rejects.toThrow("Sign-in authorization is not available")
    expect(ui.show).not.toHaveBeenCalled()
  })

  it("Freshservice that Core reports as not set up is refused before any session", async () => {
    vi.mocked(connectorsApi.managedCatalog).mockResolvedValue({configured:true,connectors:[{vendor:"freshservice",authMode:"BASIC",available:false,setupReason:"integration_missing",actions:[],support:"actions_supported"}]})
    await expect(openManagedConnector("freshservice",{name:"desk"})).rejects.toThrow("administrator setup")
    expect(connectorsApi.startManagedAuth).not.toHaveBeenCalled()
  })
})

describe("picker discovery after the managed catalog correction (Core 464c3ec88)", () => {
  const NATIVE_OAUTH = ["linear", "gitlab", "shopify", "paypal", "meta_marketing"]

  it("keeps every supported native connector and shows each vendor once", () => {
    const keys = CONNECTOR_CATALOG.map((c) => c.vendorKey)
    for (const vendor of NATIVE_OAUTH) {
      const rows = CONNECTOR_CATALOG.filter((c) => c.vendorKey === vendor)
      expect(rows, vendor).toHaveLength(1)
      expect(isManagedConnectorVendor(vendor), vendor).toBe(false)
    }
    expect(new Set(keys).size).toBe(keys.length)
  })

  it("labels providers Core does not support as unavailable, not as a sign-in", () => {
    for (const row of managedConnectorRegistry.filter((r) => !r.providerSupported)) {
      const card = CONNECTOR_CATALOG.find((c) => c.vendorKey === row.vendorKey)
      expect(card?.description, row.vendorKey).toContain("Managed authorization is not available yet.")
    }
  })

  it("never starts managed sign-in for a non-interactive provider, even if a catalog row says available", async () => {
    const nonInteractive = managedConnectorRegistry.filter(
      (r) => !["OAUTH1", "OAUTH2", "API_KEY"].includes(r.authMode) && !HOSTED_CREDENTIAL_ENTRY.has(r.vendorKey),
    )
    expect(nonInteractive.length).toBeGreaterThan(0)
    for (const row of nonInteractive) {
      vi.mocked(connectorsApi.managedCatalog).mockResolvedValue({configured:true,connectors:[{vendor:row.vendorKey,authMode:row.authMode,available:true,actions:[],support:"authorization_only"}]})
      await expect(openManagedConnector(row.vendorKey, {name:"x"}), row.vendorKey).rejects.toThrow("Sign-in authorization is not available")
    }
    expect(ui.show).not.toHaveBeenCalled()
    expect(connectorsApi.startManagedAuth).not.toHaveBeenCalled()
  })

  it("never starts managed sign-in for a provider Core reports unavailable", async () => {
    for (const row of managedConnectorRegistry.filter((r) => !r.providerSupported)) {
      vi.mocked(connectorsApi.managedCatalog).mockResolvedValue({configured:true,connectors:[{vendor:row.vendorKey,authMode:row.authMode,available:false,setupReason:"provider_not_supported",actions:[],support:"authorization_only"}]})
      await expect(openManagedConnector(row.vendorKey, {name:"x"}), row.vendorKey).rejects.toThrow()
    }
    expect(connectorsApi.startManagedAuth).not.toHaveBeenCalled()
  })
})
