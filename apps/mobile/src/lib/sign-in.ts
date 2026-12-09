import { clearPendingSignIn, loadPendingSignIn, parseAuthDeepLink, type DesktopSession } from "@companion/session"

export type DeepLinkOutcome =
  | { kind: "signed_in"; session: DesktopSession }
  | { kind: "not_ours"; message: string }
  | { kind: "expired"; message: string }
  | { kind: "code_mismatch"; message: string }
  | { kind: "invalid"; message: string }

/**
 * A gravitre://auth link arrived. It is accepted only for the sign-in this phone started, within
 * its time limit, and with the same code: any other link is refused and nothing is saved.
 */
export function acceptAuthLink(url: string): DeepLinkOutcome {
  const link = parseAuthDeepLink(url)
  if (!link) return { kind: "invalid", message: "That sign-in link wasn't complete. Start signing in again from this phone." }
  const pending = loadPendingSignIn()
  if (!pending) return { kind: "not_ours", message: "This phone didn't start that sign-in, so it was ignored." }
  if (pending.expired) {
    clearPendingSignIn()
    return { kind: "expired", message: "That sign-in took longer than 5 minutes. Start again from this phone." }
  }
  if (link.code !== pending.code) {
    return { kind: "code_mismatch", message: "The code in that sign-in doesn't match this phone's code, so it was ignored." }
  }
  clearPendingSignIn()
  return { kind: "signed_in", session: link.session }
}

/** The web page that authorizes this phone; the person checks the code matches. */
export function connectPath(code: string): string {
  return `/mobile/connect?code=${encodeURIComponent(code)}`
}
