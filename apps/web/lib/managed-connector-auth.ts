"use client"

import { connectorsApi } from "./api"
import managedConnectors from "./managed-connectors.json"

/**
 * Providers whose credential the account owner types into Nango's hosted Connect UI (never a
 * Gravitre form), matching Core's managed_setup.HOSTED_CREDENTIAL_ENTRY. Freshservice is BASIC
 * with the API key as the username. Every other BASIC provider stays refused here and in Core.
 */
export const HOSTED_CREDENTIAL_ENTRY: ReadonlySet<string> = new Set(["freshservice"])

const INTERACTIVE_AUTH_MODES = ["OAUTH1", "OAUTH2", "API_KEY"]

/** Hosted credential entry applies only to an admitted vendor whose Core-reported mode is BASIC. */
export function usesHostedCredentialEntry(vendor: string, authMode: string | undefined): boolean {
  return HOSTED_CREDENTIAL_ENTRY.has(vendor) && authMode === "BASIC"
}

export function managedProviderAvailable(catalog: Awaited<ReturnType<typeof connectorsApi.managedCatalog>> | undefined, vendor: string): boolean {
  return catalog?.configured === true && catalog.connectors.some((entry) => entry.vendor === vendor && entry.available === true)
}

/** Server webhook confirmation is authoritative; SDK events are only a prompt to poll. */
export async function waitForManagedConnection(connectorId: string, attemptId: string): Promise<void> {
  for (let attempt = 0; attempt < 30; attempt++) {
    const status = await connectorsApi.managedAuthStatus(connectorId)
    if (status.connected && status.confirmedAttemptId === attemptId) return
    await new Promise((resolve) => setTimeout(resolve, 1000))
  }
  throw new Error("Authorization completed, but activation is still pending. Refresh the connector list shortly.")
}

export async function openManagedConnector(vendor: string, data: { name: string; connectorId?: string }): Promise<boolean> {
  const catalog = await connectorsApi.managedCatalog()
  const provider = catalog.connectors.find((entry) => entry.vendor === vendor)
  const hosted = usesHostedCredentialEntry(vendor, provider?.authMode)
  if (provider?.authMode && !INTERACTIVE_AUTH_MODES.includes(provider.authMode) && !hosted) {
    throw new Error("Sign-in authorization is not available for this provider yet.")
  }
  if (!managedProviderAvailable(catalog, vendor)) throw new Error("This provider needs administrator setup before accounts can connect.")
  const [{ default: Nango }, { showManagedOAuthDialog }] = await Promise.all([
    import("@nangohq/frontend"), import("./managed-oauth-dialog"),
  ])
  const fields = provider?.inputFields ?? []
  const prepare = (connectionConfig: Record<string, string>) => connectorsApi.startManagedAuth(vendor, { ...data, connectionConfig })
  const initialSession = fields.length ? undefined : await prepare({})
  return showManagedOAuthDialog({
    name: data.name, fields, initialSession, prepare, hostedCredentialEntry: hosted,
    providerName: managedConnectors.find((entry) => entry.vendorKey === vendor)?.type,
    authorize: (session) => {
      if (hosted) {
        return enterCredentialInHostedUI(new Nango({ connectSessionToken: session.sessionToken }), session.sessionToken)
          .then(() => waitForManagedConnection(session.connectorId, session.attemptId))
      }
      // Invoked synchronously from the user's click, preserving browser popup permission.
      const client = new Nango({ connectSessionToken: session.sessionToken })
      const options = { params: session.connectionConfig ?? {}, detectClosedAuthWindow: true }
      return (session.reconnect ? client.reconnect(session.integrationId, options) : client.auth(session.integrationId, options))
        .then(() => waitForManagedConnection(session.connectorId, session.attemptId))
    },
  })
}

type HostedConnectClient = Pick<import("@nangohq/frontend").default, "openConnectUI">

/**
 * Opens Nango's hosted Connect UI for the session Core prepared. The credential is typed there and
 * never passes through Gravitre. openConnectUI mounts it immediately. Resolves when Nango reports a connection; Core's webhook for this
 * exact attempt is still what marks it connected. Closing the window cancels; an error rejects.
 */
export function enterCredentialInHostedUI(client: HostedConnectClient, sessionToken: string): Promise<void> {
  return new Promise((resolve, reject) => {
    let done = false
    const ui = client.openConnectUI({
      sessionToken,
      detectClosedAuthWindow: true,
      onEvent: (event) => {
        if (done) return
        if (event.type === "connect") {
          done = true
          ui.close()
          resolve()
        } else if (event.type === "close") {
          done = true
          reject({ type: "authorization_cancelled" })
        } else if (event.type === "error") {
          done = true
          ui.close()
          reject({ type: "hosted_entry_failed" })
        }
      },
    })
  })
}
