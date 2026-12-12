import type { SecureStore } from "./secure-store"
import type { PhoneProfile } from "./profile"
import { parseHandoffLink as parseShared, redeemHandoff as redeemShared, type HandoffLink, type Redemption } from "@companion/handoff"

/**
 * The phone's side of Core's native sign-in handoff. The protocol (verifier, challenge, link,
 * redemption) is shared with desktop in @companion/handoff; the phone adds where the verifier
 * waits while the browser is open, and redeems as client "mobile".
 */
export { challengeFor, newVerifier, type HandoffLink, type Redemption } from "@companion/handoff"

const VERIFIER_NAME = "signin_verifier"

/**
 * Where the verifier waits while the browser is open: secure storage (the Keychain) when it
 * accepts it, so it survives the phone pausing the app, otherwise memory for this launch.
 * Taking it removes it: a verifier is used for one redemption at most.
 */
export function createVerifierVault(secure: SecureStore) {
  let memory: string | null = null
  return {
    async put(verifier: string) {
      memory = verifier
      try { await secure.set(VERIFIER_NAME, verifier) } catch { /* memory only for this launch */ }
    },
    async take(): Promise<string | null> {
      let stored: string | null = null
      try { stored = await secure.get(VERIFIER_NAME) } catch { stored = null }
      const verifier = stored ?? memory
      memory = null
      await secure.delete(VERIFIER_NAME).catch(() => {})
      return verifier
    },
    async clear() {
      memory = null
      await secure.delete(VERIFIER_NAME).catch(() => {})
    },
  }
}
export type VerifierVault = ReturnType<typeof createVerifierVault>

export function parseHandoffLink(url: string, profile: PhoneProfile): HandoffLink | null {
  return parseShared(url, profile)
}

export function redeemHandoff(link: HandoffLink, verifier: string, profile: PhoneProfile): Promise<Redemption> {
  return redeemShared(link, verifier, "mobile", profile)
}
