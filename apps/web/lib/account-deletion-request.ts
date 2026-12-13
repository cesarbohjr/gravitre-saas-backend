/**
 * Account deletion request: mock-only states (founder directive 7665552214, 2026-12-13).
 *
 * Core's authenticated contract (draft 7665510706) is
 * queued behind M1. Until Core publishes it, Front keeps ONLY presentational states: nothing
 * here sends a request, records one, notifies anyone, or deletes an account or workspace.
 * There is deliberately no submit function and no endpoint constant in this module.
 */

/** Stays false until Core publishes the contract and the founder authorizes fulfillment. */
export const ACCOUNT_DELETION_REQUEST_LIVE = false as const

export type AccountDeletionRequestState =
  | "confirm" // signed-in person is asked to confirm
  | "handover" // sole admin of workspaces with other members: hand over first
  | "received" // Core confirmed a request (status "received")
  | "open" // reopened later: GET returned the open request
  | "unconfirmed" // POST got no answer: held, checked with GET, never retried automatically
  | "refused" // Core refused: no request was recorded
  | "signed_out" // 401: the public page (email) is the way in

export interface SoleAdminWorkspace {
  id: string
  name: string
  member_count: number
}

export interface MockDeletionRequest {
  request_id: string
  created_at: string
}

export const ACCOUNT_DELETION_COPY = {
  preview: "Preview only. Nothing is sent and no account is deleted.",
  confirm: {
    title: "Delete your account",
    body: "We record your request and confirm it here. A person at Gravitre then deletes your account by hand.",
    signOutNote: "Signing out or uninstalling the app doesn't delete your account.",
    acknowledge: "I understand my account will be deleted",
    action: "Request deletion",
    cancel: "Cancel",
  },
  handover: {
    title: (count: number) =>
      count === 1
        ? "You're the only admin of a workspace with other people in it"
        : `You're the only admin of ${count} workspaces with other people in them`,
    body: "Make someone else an admin first. Otherwise these workspaces are deleted with your account.",
    members: (n: number) => (n === 1 ? "1 other member" : `${n} other members`),
    handOver: "Hand over first",
    deleteAnyway: "Delete them with my account",
  },
  received: {
    title: "Request received",
    body: "Nothing has been deleted yet. A person at Gravitre handles your request by hand.",
  },
  open: {
    title: "You've already asked to delete this account",
    body: "Nothing has been deleted yet. You don't need to ask again.",
  },
  unconfirmed: {
    title: "We couldn't confirm your request",
    body: "Gravitre didn't answer, so we don't know whether your request was recorded. Check its status before asking again.",
    action: "Check status",
  },
  refused: {
    title: "Your request wasn't recorded",
    body: "Gravitre refused the request, so nothing was recorded and nothing was deleted.",
  },
  signedOut: {
    title: "Sign in to ask from here",
    body: "If you can't sign in, email us from the address you use with Gravitre.",
    action: "Ask by email",
  },
} as const

export const ACCOUNT_DELETION_PUBLIC_PAGE = "/delete-account"

/** Who counts for the hand-over notice: workspaces with at least one OTHER member. */
export function handoverWorkspaces(workspaces: readonly SoleAdminWorkspace[] | null | undefined): SoleAdminWorkspace[] {
  return (workspaces ?? []).filter((w) => Number.isFinite(w.member_count) && w.member_count > 0)
}

/** Formats an ISO time in the viewer's zone without inventing one when the value is bad. */
export function formatRequestTime(iso: string, timeZone?: string): string | null {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  return new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeStyle: "short", timeZone }).format(d)
}
