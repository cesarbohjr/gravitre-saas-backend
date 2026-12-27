import { ACCESS_REMOVED_MESSAGE, isMembershipDenied } from "@/lib/api-error-message"
import { ApiError, PlanRequiredApiError, RateLimitError, RequestTimeoutError, WorkspaceChangedError } from "@/lib/fetcher"

/**
 * What a person sees when a Goal can't be loaded. Core's refusal is kept as it is (the request still failed with
 * its own status and the page still shows no statement, credit or counts); only the wording changes. Server
 * detail, which can carry database text such as "Cannot coerce the result to a single JSON object", is never
 * shown: it stays on the error object (and the network response) for developers. `status` is the HTTP status
 * for diagnostics, or null when the request never got one.
 */
export type GoalLoadProblem = {
  title: string
  message: string
  /** False when retrying can't help (the Goal isn't there, or the person may not see it). */
  retry: boolean
  status: number | null
}

const UNAVAILABLE: Omit<GoalLoadProblem, "status"> = {
  title: "Could not load this goal",
  message: "Gravitre couldn't load this goal right now. Try again in a moment.",
  retry: true,
}

/** Refused, not merely unreachable: what was loaded before must not stay on the page. */
export function goalAccessRefused(error: unknown): boolean {
  return error instanceof ApiError && error.status === 403
}

export function describeGoalLoadError(error: unknown): GoalLoadProblem {
  // Our own messages, written for people: keep them.
  if (error instanceof WorkspaceChangedError) return { title: "Could not load this goal", message: error.message, retry: true, status: null }
  if (error instanceof PlanRequiredApiError) return { title: "Could not load this goal", message: error.message, retry: false, status: 402 }
  if (error instanceof RequestTimeoutError) {
    return { title: "Could not load this goal", message: "Gravitre took too long to answer. Try again.", retry: true, status: null }
  }
  if (error instanceof RateLimitError) {
    return { title: "Could not load this goal", message: "Too many requests just now. Wait a moment, then try again.", retry: true, status: 429 }
  }
  if (error instanceof ApiError) {
    if (error.status === 404) {
      return {
        title: "Goal not found",
        message: "This goal isn't in the workspace you're using. It may have been removed, or it belongs to another workspace.",
        retry: false,
        status: 404,
      }
    }
    if (error.status === 403 && isMembershipDenied(error.message)) {
      return { title: "No access to this workspace", message: ACCESS_REMOVED_MESSAGE, retry: false, status: 403 }
    }
    if (error.status === 403) {
      return { title: "No access to this goal", message: "You don't have access to this goal in this workspace.", retry: false, status: 403 }
    }
    if (error.status === 401) {
      return { title: "Could not load this goal", message: "Your session has ended. Sign in again to see this goal.", retry: false, status: 401 }
    }
    return { ...UNAVAILABLE, status: error.status || null }
  }
  return { ...UNAVAILABLE, status: null }
}
