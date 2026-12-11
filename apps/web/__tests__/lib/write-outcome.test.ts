import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const f = vi.hoisted(() => ({
  selection: { orgId: "workspace-a", environment: "staging" },
  token: vi.fn<() => Promise<string | null>>(),
}))
vi.mock("@/lib/org-context", () => ({
  getSelectedOrgFromStorage: () => ({ id: f.selection.orgId }),
  recoverSelectedOrgAfterMembershipDenied: vi.fn(),
}))
vi.mock("@/lib/environment-context", () => ({
  getEnvironmentHeader: () => f.selection.environment,
  getSelectedEnvironmentFromStorage: () => f.selection.environment,
}))
vi.mock("@/lib/department-context", () => ({ getDepartmentHeader: () => null }))
vi.mock("@/lib/auth-context", () => ({ getAccessToken: f.token }))
vi.mock("@/lib/auth-transition", () => ({ clearAuthTransition: vi.fn() }))
vi.mock("@/lib/billing-plan-required", () => ({ emitPlanRequired: vi.fn() }))
vi.mock("@/lib/supabaseClient", () => ({ supabaseClient: { auth: {} } }))

import { ApiError, RequestTimeoutError, WorkspaceChangedError } from "@/lib/fetcher"
import { ApiRequestError } from "@/lib/api"
import { intelligenceEvidenceApi } from "@/lib/intelligence-evidence-api"
import { classifyWriteFailure, playStartFailureMessage, saveFailureMessage } from "@/lib/write-outcome"
import { promotionFailure } from "@/lib/goals/goal-promotion"
import { SettingsRequestError } from "@/lib/settings-api/security"

const scope = { orgId: "workspace-a", environment: "staging" }
const FALSE_NON_EVENT = /not started|nothing was changed|nothing changed|wasn't started/i

async function failedRun(): Promise<unknown> {
  try {
    await intelligenceEvidenceApi.runEvidenceRecommendation("rec-1", "inst-1", scope)
  } catch (error) {
    return error
  }
  throw new Error("expected the run to fail")
}

describe("classifying a play start that didn't return a success", () => {
  beforeEach(() => {
    f.selection.orgId = "workspace-a"
    f.selection.environment = "staging"
    f.token.mockReset().mockResolvedValue("fixture")
    vi.stubGlobal("window", { location: { origin: "https://example.invalid" }, sessionStorage: { removeItem: vi.fn() } })
  })
  afterEach(() => vi.unstubAllGlobals())

  it("calls a request stopped before sending 'not sent', and nothing is dispatched", async () => {
    const send = vi.fn()
    vi.stubGlobal("fetch", send)
    f.selection.orgId = "workspace-b"
    const error = await failedRun()
    expect(error).toBeInstanceOf(WorkspaceChangedError)
    expect((error as WorkspaceChangedError).sent).toBe(false)
    expect(send).not.toHaveBeenCalled()
    expect(classifyWriteFailure(error).kind).toBe("not_sent")
  })

  it("never calls a request 'not sent' once the server received it, even after a workspace switch", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => {
      f.selection.orgId = "workspace-b"
      return new Response(JSON.stringify({ playKey: "customer-rescue" }), { status: 200 })
    }))
    const error = await failedRun()
    expect((error as WorkspaceChangedError).sent).toBe(true)
    const failure = classifyWriteFailure(error)
    expect(failure.kind).toBe("uncertain")
    expect(playStartFailureMessage(failure)).not.toMatch(FALSE_NON_EVENT)
  })

  it("treats a lost connection as uncertain and never as a non-event", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch") }))
    const failure = classifyWriteFailure(await failedRun())
    expect(failure.kind).toBe("uncertain")
    const message = playStartFailureMessage(failure)
    expect(message).toContain("We couldn't confirm whether the play started")
    expect(message).toContain("Don't send it again")
    expect(message).not.toMatch(FALSE_NON_EVENT)
  })

  it("treats Core's reconciliation answer (503) as uncertain", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(
      JSON.stringify({ detail: "Play handoff requires reconciliation; do not retry automatically" }), { status: 503 },
    )))
    const error = await failedRun()
    expect(error).toBeInstanceOf(ApiError)
    expect(classifyWriteFailure(error)).toMatchObject({ kind: "uncertain", status: 503 })
  })

  it("treats Core's 409 as an existing request to inspect, not a new failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(
      JSON.stringify({ detail: "Recommendation handoff already claimed or unavailable" }), { status: 409 },
    )))
    const failure = classifyWriteFailure(await failedRun())
    expect(failure.kind).toBe("existing")
    expect(playStartFailureMessage(failure)).toBe(
      "A play request for this recommendation already exists. Check its status below instead of sending another.",
    )
  })

  it.each([403, 404, 422])("reports Core's %i as a confirmed refusal with its reason", async (status) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "Evidence recommendation not found" }), { status })))
    const failure = classifyWriteFailure(await failedRun())
    expect(failure).toMatchObject({ kind: "refused", status })
    expect(playStartFailureMessage(failure)).toBe(
      "Gravitre refused this request, so no play was started. Reason: Evidence recommendation not found.",
    )
  })

  it("never retries a write on its own", async () => {
    const send = vi.fn(async () => { throw new TypeError("Failed to fetch") })
    vi.stubGlobal("fetch", send)
    await failedRun()
    expect(send).toHaveBeenCalledTimes(1)
  })
})

describe("classification without a network", () => {
  it("sorts statuses by what Core actually said", () => {
    expect(classifyWriteFailure(new RequestTimeoutError(30_000)).kind).toBe("uncertain")
    expect(classifyWriteFailure(new ApiError("Bad gateway", 502)).kind).toBe("uncertain")
    expect(classifyWriteFailure(new ApiRequestError("Gone", 404, {})).kind).toBe("refused")
    expect(classifyWriteFailure(new ApiRequestError("Taken", 409, {})).kind).toBe("existing")
    expect(classifyWriteFailure(new Error("something odd")).kind).toBe("uncertain")
    expect(classifyWriteFailure("odd").kind).toBe("uncertain")
  })

  it("only says a setting didn't change when Core refused it", () => {
    expect(saveFailureMessage(new ApiError("Two roles are named Ops.", 400), "x")).toEqual({
      message: "Two roles are named Ops. Nothing was changed.", uncertain: false,
    })
    const unknown = saveFailureMessage(new TypeError("Failed to fetch"), "x")
    expect(unknown.uncertain).toBe(true)
    expect(unknown.message).not.toMatch(FALSE_NON_EVENT)
    expect(saveFailureMessage(new WorkspaceChangedError(false), "x").message).toBe(
      "Nothing was sent, because your workspace or environment changed.",
    )
  })

  it("reads the status the settings helpers keep, so a settings refusal isn't called unknown", () => {
    expect(saveFailureMessage(new SettingsRequestError("Only owners can change security.", 403), "x")).toEqual({
      message: "Only owners can change security. Nothing was changed.", uncertain: false,
    })
    const noAnswer = saveFailureMessage(new SettingsRequestError("Service unavailable", 503), "x")
    expect(noAnswer.uncertain).toBe(true)
    expect(noAnswer.message).not.toMatch(FALSE_NON_EVENT)
  })

  it("keeps a timed-out goal promotion unknown instead of 'Nothing was changed'", () => {
    expect(promotionFailure(new RequestTimeoutError(30_000))).toEqual({ kind: "unknown" })
    expect(promotionFailure(new WorkspaceChangedError(true))).toEqual({ kind: "unknown" })
    expect(promotionFailure(new WorkspaceChangedError(false))).toMatchObject({ kind: "refused" })
  })
})
