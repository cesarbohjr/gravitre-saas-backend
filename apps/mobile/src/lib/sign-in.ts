import { clearPendingSignIn, loadPendingSignIn, type DesktopSession } from "@companion/session"
import { PRODUCTION_PROFILE, type PhoneProfile } from "./profile"
import { parseHandoffLink, redeemHandoff, type VerifierVault } from "./handoff"
import { connectQuery } from "@companion/handoff"

export type DeepLinkOutcome =
  | { kind: "signed_in"; session: DesktopSession }
  | { kind: "not_ours"; message: string }
  | { kind: "expired"; message: string }
  | { kind: "code_mismatch"; message: string }
  | { kind: "invalid"; message: string }
  | { kind: "refused"; message: string }
  | { kind: "failed"; message: string }

export const HANDOFF_EXPIRED = "That sign-in expired or was already used. Start again from this phone."
export const HANDOFF_REFUSED = "Gravitre couldn't confirm that sign-in came from this phone, so it was refused. Start again from this phone."
export const HANDOFF_FAILED = "Gravitre didn't finish signing you in. Start again from this phone."
export const HANDOFF_LOST = "This phone lost track of that sign-in, so it was ignored. Start again from this phone."
// (Phone wording; desktop's says "this device". The protocol is shared in @companion/handoff.)

/**
 * A gravitre://auth link arrived. It is acted on only for the sign-in this phone started, within
 * its time limit, with the same code, on this build's own scheme (gravitre-qa:// for a QA build).
 * The link carries a handoff id, never a token; the session comes from Core only when this
 * phone's verifier matches. Any other link is refused and nothing is saved.
 */
export async function completeSignIn(url: string, vault: VerifierVault, profile: PhoneProfile = PRODUCTION_PROFILE): Promise<DeepLinkOutcome> {
  const link = parseHandoffLink(url, profile)
  if (!link) return { kind: "invalid", message: "That sign-in link wasn't complete. Start signing in again from this phone." }
  const pending = loadPendingSignIn()
  if (!pending) return { kind: "not_ours", message: "This phone didn't start that sign-in, so it was ignored." }
  if (pending.expired) {
    clearPendingSignIn()
    await vault.clear()
    return { kind: "expired", message: "That sign-in took longer than 5 minutes. Start again from this phone." }
  }
  if (link.code !== pending.code) {
    return { kind: "code_mismatch", message: "The code in that sign-in doesn't match this phone's code, so it was ignored." }
  }
  // Claimed before anything is awaited, so a second copy of the link finds no sign-in to finish.
  clearPendingSignIn()
  const verifier = await vault.take()
  if (!verifier) return { kind: "failed", message: HANDOFF_LOST }
  const result = await redeemHandoff(link, verifier, profile)
  if (result.kind === "ok") return { kind: "signed_in", session: result.session }
  if (result.kind === "expired") return { kind: "expired", message: HANDOFF_EXPIRED }
  if (result.kind === "refused") return { kind: "refused", message: HANDOFF_REFUSED }
  return { kind: "failed", message: HANDOFF_FAILED }
}

/** The web page that authorizes this phone; the person checks the code matches. Only the challenge leaves the phone. */
export function connectPath(code: string, challenge: string): string {
  return `/mobile/connect?${connectQuery(code, challenge)}`
}
