import { mayRecoverWorkspaceRequest, sameRequestWorkspace, type RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { getSelectedEnvironmentFromStorage } from "@/lib/environment-context"
import { extractApiErrorMessage, isMembershipDenied } from "@/lib/api-error-message"
import { getSelectedOrgFromStorage } from "@/lib/org-context"
import { getEnvironmentHeader } from "@/lib/environment-context"
import { getDepartmentHeader } from "@/lib/department-context"
import { getAccessToken } from "@/lib/auth-context"
import { clearAuthTransition } from "@/lib/auth-transition"
import { emitPlanRequired, type PlanRequiredDetail, type PlanRequiredOrigin } from "@/lib/billing-plan-required"

/** The workspace each response's request was sent for, so a late answer is never applied to another. */
const responseOrigins = new WeakMap<Response, PlanRequiredOrigin>()
import { supabaseClient } from "@/lib/supabaseClient"

/** Default ceiling for browser API calls — prevents infinite spinners on hung backends. */
export const DEFAULT_API_TIMEOUT_MS = 60_000

type ApiFetchInit = RequestInit & {
  timeoutMs?: number
  workspaceScope?: RequestWorkspaceScope
  /** Internal: already attempted stale-org recovery for this call. */
  __orgMembershipRecovered?: boolean
}

function withSelectedOrg(url: string, orgId: string | null, pinned = false): string {
  if (typeof window === "undefined" || !url.startsWith("/api/")) return url
  if (!orgId) return url
  const requestUrl = new URL(url, window.location.origin)
  if (pinned || !requestUrl.searchParams.get("org_id")) {
    requestUrl.searchParams.set("org_id", orgId)
  }
  return `${requestUrl.pathname}${requestUrl.search}`
}

async function hasLiveSupabaseSession(): Promise<boolean> {
  try {
    // Bound the call: supabase-js getUser() can hang during a concurrent
    // refresh, which would otherwise stall the 401 handling path forever.
    const result = await Promise.race([
      supabaseClient.auth.getUser(),
      new Promise<null>((resolve) => setTimeout(() => resolve(null), 5000)),
    ])
    return Boolean(result?.data?.user)
  } catch {
    return false
  }
}

async function maybeRecoverStaleOrgAndRetry(
  url: string,
  init: ApiFetchInit | undefined,
  response: Response,
  refusedOrgId: string | null,
): Promise<Response | null> {
  if (typeof window === "undefined") return null
  if (response.status !== 403) return null
  if (init?.__orgMembershipRecovered || !mayRecoverWorkspaceRequest(init?.method, Boolean(init?.workspaceScope))) return null

  let detail = ""
  try {
    const payload = JSON.parse(await readWithin(response.clone(), init?.timeoutMs ?? DEFAULT_API_TIMEOUT_MS))
    detail = extractApiErrorMessage(payload) ?? ""
  } catch {
    return null
  }
  if (!isMembershipDenied(detail)) return null

  const { recoverSelectedOrgAfterMembershipDenied } = await import("@/lib/org-context")
  const nextOrgId = await recoverSelectedOrgAfterMembershipDenied(refusedOrgId)
  if (!nextOrgId) return null

  const retryHeaders = new Headers(init?.headers)
  retryHeaders.delete("x-org-id")
  // Drop stale org_id query so withSelectedOrg injects the recovered id.
  let retryUrl = url
  try {
    if (url.startsWith("/api/")) {
      const parsed = new URL(url, window.location.origin)
      parsed.searchParams.delete("org_id")
      retryUrl = `${parsed.pathname}${parsed.search}`
    }
  } catch {
    retryUrl = url
  }

  return apiFetch(retryUrl, {
    ...init,
    headers: retryHeaders,
    __orgMembershipRecovered: true,
  })
}

export async function apiFetch(
  url: string,
  init?: ApiFetchInit,
): Promise<Response> {
  const headers = new Headers(init?.headers)
  if (!headers.has("accept")) {
    headers.set("accept", "application/json")
  }

  const scope = init?.workspaceScope
  const requireCurrentScope = (sent: boolean) => {
    if (scope && (scope.isCurrent?.() === false || !sameRequestWorkspace(
      scope, getSelectedOrgFromStorage()?.id ?? null, getSelectedEnvironmentFromStorage(),
    ))) throw new WorkspaceChangedError(sent)
  }
  let token: string | null = null
  if (typeof window !== "undefined") {
    requireCurrentScope(false)
    token = await getAccessToken()
    requireCurrentScope(false)
    if (token && !headers.has("Authorization")) {
      headers.set("Authorization", `Bearer ${token}`)
    }
    const selectedOrg = getSelectedOrgFromStorage()
    if (scope) {
      headers.set("x-org-id", scope.orgId)
      headers.set("x-environment", scope.environment)
    }
    if (selectedOrg?.id && !headers.has("x-org-id")) {
      headers.set("x-org-id", selectedOrg.id)
    }
    if (!headers.has("x-environment")) {
      headers.set("x-environment", getEnvironmentHeader())
    }
    const department = getDepartmentHeader()
    if (department && !headers.has("x-department")) {
      headers.set("x-department", department)
    }
  }

  const timeoutMs = init?.timeoutMs ?? DEFAULT_API_TIMEOUT_MS
  const { timeoutMs: _timeoutMs, __orgMembershipRecovered: _recovered, workspaceScope: _scope, ...fetchInit } = init ?? {}
  const timeoutController = new AbortController()
  const timeoutId = setTimeout(() => {
    timeoutController.abort(new DOMException("Request timed out", "TimeoutError"))
  }, timeoutMs)

  let response: Response
  try {
    response = await fetch(withSelectedOrg(url, headers.get("x-org-id"), Boolean(scope)), {
      ...fetchInit,
      headers,
      cache: fetchInit.cache ?? "no-store",
      signal: fetchInit.signal ?? timeoutController.signal,
    })
  } catch (error) {
    if (
      error instanceof DOMException &&
      (error.name === "TimeoutError" || error.name === "AbortError")
    ) {
      throw new RequestTimeoutError(timeoutMs)
    }
    throw error
  } finally {
    clearTimeout(timeoutId)
  }

  // The request reached the server, so its effect is unknown here: never report it as not sent.
  if (typeof window !== "undefined") requireCurrentScope(true)

  const origin: PlanRequiredOrigin = { orgId: headers.get("x-org-id"), environment: headers.get("x-environment") }
  responseOrigins.set(response, origin)

  if (response.ok && typeof window !== "undefined") {
    window.sessionStorage.removeItem("gravitre_auth_login_redirect")
  }

  const recovered = await maybeRecoverStaleOrgAndRetry(url, init, response, origin.orgId ?? null)
  if (recovered) return recovered

  if (response.status === 402 && typeof window !== "undefined") {
    try {
      const payload = JSON.parse(await readWithin(response.clone(), timeoutMs)) as PlanRequiredDetail
      if (payload?.error === "plan_required") {
        emitPlanRequired(payload, { origin })
      }
    } catch {
      // ignore parse errors
    }
  }

  if (response.status === 429) {
    const retryAfterHeader = response.headers.get("Retry-After")
    const retryAfter = retryAfterHeader ? parseInt(retryAfterHeader, 10) : 60
    throw new RateLimitError(Number.isFinite(retryAfter) ? retryAfter : 60)
  }

  if (response.status === 401 && typeof window !== "undefined") {
    const currentPath = window.location.pathname
    const oauthReturn =
      typeof window !== "undefined"
        ? new URLSearchParams(window.location.search).get("oauth")
        : null
    const deferredAuthPages = [
      "/get-started",
      "/login",
      "/forgot-password",
      "/auth",
    ]
    const shouldSkipRedirect = deferredAuthPages.some((page) =>
      currentPath.startsWith(page)
    ) || (
      currentPath.startsWith("/connectors") &&
      (oauthReturn === "success" || oauthReturn === "error")
    )

    if (!shouldSkipRedirect) {
      const alreadyRedirecting =
        window.sessionStorage.getItem("gravitre_auth_login_redirect") === "1"

      // Supabase session may still be valid while the API JWT is rejected (config mismatch).
      if (await hasLiveSupabaseSession()) {
        console.warn(
          "[apiFetch] Backend returned 401 but Supabase session is valid — not signing out.",
        )
        throw new ApiError("API authentication failed", 401)
      }

      if (!alreadyRedirecting) {
        window.sessionStorage.setItem("gravitre_auth_login_redirect", "1")
        clearAuthTransition()
        const loginUrl = new URL("/login", window.location.origin)
        loginUrl.searchParams.set("error", "session_expired")
        loginUrl.searchParams.set("redirect", currentPath)
        window.location.assign(loginUrl.toString())
      }
    }
    throw new ApiError("Session expired", 401)
  }

  return response
}

/**
 * The active workspace or environment no longer matches the one a scoped request was made for.
 * `sent: false` means it was stopped before leaving the browser; `sent: true` means the server
 * received it and its answer was withheld, so what it did is unknown here.
 */
export class WorkspaceChangedError extends Error {
  readonly sent: boolean

  constructor(sent: boolean) {
    super(sent
      ? "Your workspace or environment changed after this request was sent, so its result isn't shown here. Check it in the workspace it was sent to."
      : "Your workspace or environment changed. Review the request again.")
    this.name = "WorkspaceChangedError"
    this.sent = sent
  }
}

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.name = "ApiError"
    this.status = status
  }
}

export class PlanRequiredApiError extends ApiError {
  planDetail: PlanRequiredDetail

  constructor(planDetail: PlanRequiredDetail) {
    super(
      planDetail.message?.trim() ||
        "Your trial has ended. Upgrade to continue using Gravitre.",
      402,
    )
    this.name = "PlanRequiredApiError"
    this.planDetail = planDetail
  }
}

export class RateLimitError extends ApiError {
  retryAfterSeconds: number

  constructor(retryAfterSeconds: number) {
    super(
      `Too many requests — try again in ${retryAfterSeconds} seconds.`,
      429,
    )
    this.name = "RateLimitError"
    this.retryAfterSeconds = retryAfterSeconds
  }
}

export class RequestTimeoutError extends ApiError {
  timeoutMs: number

  constructor(timeoutMs: number) {
    const seconds = Math.round(timeoutMs / 1000)
    super(
      `Request timed out after ${seconds} seconds. Check your connection and try again.`,
      408,
    )
    this.name = "RequestTimeoutError"
    this.timeoutMs = timeoutMs
  }
}

export function formatUnknownError(error: unknown, fallback = "Something went wrong"): string {
  if (error instanceof Error && error.message.trim()) return error.message
  if (typeof error === "string" && error.trim()) return error
  if (error && typeof error === "object") {
    const record = error as Record<string, unknown>
    if (typeof record.message === "string" && record.message.trim()) return record.message
    if (typeof record.detail === "string" && record.detail.trim()) return record.detail
    if (typeof record.error === "string" && record.error.trim()) return record.error
  }
  return fallback
}

function formatErrorPayload(payload: unknown): string | null {
  return extractApiErrorMessage(payload)
}

/** The reply's text. apiFetch's limit ends when a reply starts, so one that starts and never finishes needs its own. */
async function readWithin(response: Response, timeoutMs: number): Promise<string> {
  let timer: ReturnType<typeof setTimeout> | undefined
  try {
    return await Promise.race([
      response.text(),
      new Promise<never>((_, reject) => { timer = setTimeout(() => reject(new RequestTimeoutError(timeoutMs)), timeoutMs) }),
    ])
  } finally {
    clearTimeout(timer)
  }
}

export async function fetcher<T>(url: string, init?: ApiFetchInit): Promise<T> {
  const response = await apiFetch(url, init)
  const timeoutMs = init?.timeoutMs ?? DEFAULT_API_TIMEOUT_MS

  if (!response.ok) {
    let detail = `Request failed with status ${response.status}`
    try {
      const payload = JSON.parse(await readWithin(response, timeoutMs))
      detail = formatErrorPayload(payload) ?? detail
      if (
        response.status === 402 &&
        payload &&
        typeof payload === "object" &&
        (payload as PlanRequiredDetail).error === "plan_required"
      ) {
        const planDetail = payload as PlanRequiredDetail
        emitPlanRequired(planDetail, { origin: responseOrigins.get(response) })
        throw new PlanRequiredApiError(planDetail)
      }
    } catch (parseError) {
      if (parseError instanceof PlanRequiredApiError) {
        throw parseError
      }
      // Keep default detail when body is not JSON or never finished: the status already says what happened.
    }
    throw new ApiError(detail, response.status)
  }

  const text = await readWithin(response, timeoutMs)
  if (!text.trim()) {
    return {} as T
  }
  try {
    return JSON.parse(text) as T
  } catch {
    throw new ApiError("Invalid JSON response from server", response.status)
  }
}

declare global {
  interface Window {
    __gravitreApiFetch?: typeof apiFetch
  }
}

if (typeof window !== "undefined" && process.env.NEXT_PUBLIC_PLAYWRIGHT_E2E === "1") {
  window.__gravitreApiFetch = apiFetch
}
