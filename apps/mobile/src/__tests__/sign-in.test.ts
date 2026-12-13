import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { loadPendingSignIn, savePendingSignIn, PENDING_TTL_MS } from "@companion/session"
import { completeSignIn, connectPath, HANDOFF_EXPIRED, HANDOFF_FAILED, HANDOFF_LOST, HANDOFF_REFUSED } from "../lib/sign-in"
import { challengeFor, createVerifierVault, newVerifier, parseHandoffLink } from "../lib/handoff"
import { memorySecureStore } from "../lib/secure-store"
import { PRODUCTION_PROFILE } from "../lib/profile"

const HANDOFF = "H".repeat(43)
const link = (code: string, extra: Record<string, string> = {}) =>
  `gravitre://auth?${new URLSearchParams({ handoff_id: HANDOFF, org_id: "org-1", code, api_base: PRODUCTION_PROFILE.apiBase, app_base: "https://gravitre.app", ...extra })}`

/** Core's published rules: one redemption per handoff; the verifier's S256 and the client must match. */
function fakeCore(challenge: string, client = "mobile") {
  let spent = false
  const calls: Array<{ url: string; body: Record<string, string> }> = []
  const fetchMock = vi.fn(async (url: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body)) as Record<string, string>
    calls.push({ url, body })
    if (spent || body.handoff_id !== HANDOFF) return Response.json({ detail: "Device authorization expired or already used" }, { status: 410 })
    spent = true
    if (body.client !== client || (await challengeFor(body.code_verifier)) !== challenge) return Response.json({ detail: "Device authorization mismatch" }, { status: 403 })
    return Response.json({ access_token: "access-1", refresh_token: "refresh-1", expires_at: 2_000_000_000, user_id: "u" })
  })
  vi.stubGlobal("fetch", fetchMock)
  return { calls, fetchMock }
}

async function started(code = "ABC234") {
  const vault = createVerifierVault(memorySecureStore())
  const verifier = newVerifier()
  await vault.put(verifier)
  savePendingSignIn(code)
  return { vault, verifier, challenge: await challengeFor(verifier) }
}

beforeEach(() => { localStorage.clear(); vi.useRealTimers() })
afterEach(() => vi.unstubAllGlobals())

describe("S256 verifier and challenge", () => {
  it("matches RFC 7636's example and makes a fresh 43-character verifier each time", async () => {
    expect(await challengeFor("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")).toBe("E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")
    const a = newVerifier()
    expect(a).toMatch(/^[A-Za-z0-9_-]{43}$/)
    expect(newVerifier()).not.toBe(a)
  })

  it("only the challenge goes to the browser, never the verifier", async () => {
    const verifier = newVerifier()
    const path = connectPath("ABC234", await challengeFor(verifier))
    expect(path).toBe(`/mobile/connect?code=ABC234&code_challenge=${await challengeFor(verifier)}&code_challenge_method=S256`)
    expect(path).not.toContain(verifier)
  })

  it("the vault gives a verifier out once, and keeps it in memory when secure storage refuses it", async () => {
    const secure = memorySecureStore()
    const vault = createVerifierVault(secure)
    await vault.put("v1")
    expect(await secure.get("signin_verifier")).toBe("v1")
    expect(await vault.take()).toBe("v1")
    expect(await vault.take()).toBeNull()
    expect(await secure.get("signin_verifier")).toBeNull()
    secure.failWrites = true
    await vault.put("v2")
    expect(await vault.take()).toBe("v2")
  })
})

describe("phone sign-in through Core's handoff", () => {
  it("redeems the handoff with this phone's verifier, as client mobile, and signs in", async () => {
    const { vault, verifier, challenge } = await started()
    const core = fakeCore(challenge)
    const out = await completeSignIn(link("ABC234"), vault)
    expect(out.kind).toBe("signed_in")
    expect(core.calls).toEqual([{ url: `${PRODUCTION_PROFILE.apiBase}/api/auth/companion-handoff`, body: { client: "mobile", handoff_id: HANDOFF, code_verifier: verifier } }])
    if (out.kind === "signed_in") {
      expect(out.session).toMatchObject({ accessToken: "access-1", refreshToken: "refresh-1", orgId: "org-1", apiBase: PRODUCTION_PROFILE.apiBase })
    }
  })

  it("a second copy of the link finds no sign-in to finish and calls Core no more", async () => {
    const { vault, challenge } = await started()
    const core = fakeCore(challenge)
    expect((await completeSignIn(link("ABC234"), vault)).kind).toBe("signed_in")
    expect((await completeSignIn(link("ABC234"), vault)).kind).toBe("not_ours")
    expect(core.fetchMock).toHaveBeenCalledTimes(1)
  })

  it("410 (expired or used) and 403 (verifier or client mismatch) each end the sign-in, once, without a retry", async () => {
    for (const [status, kind, message] of [[410, "expired", HANDOFF_EXPIRED], [403, "refused", HANDOFF_REFUSED], [503, "failed", HANDOFF_FAILED]] as const) {
      localStorage.clear()
      const { vault } = await started()
      const fetchMock = vi.fn(async () => Response.json({ detail: "x" }, { status }))
      vi.stubGlobal("fetch", fetchMock)
      expect(await completeSignIn(link("ABC234"), vault)).toEqual({ kind, message })
      expect(fetchMock).toHaveBeenCalledTimes(1)
      expect(loadPendingSignIn()).toBeNull()
      expect(await vault.take()).toBeNull()
    }
  })

  it("Core refuses another device's verifier: a handoff intercepted on its way back is useless", async () => {
    const { vault, challenge } = await started()
    fakeCore(challenge)
    const attacker = createVerifierVault(memorySecureStore())
    await attacker.put(newVerifier())
    expect((await completeSignIn(link("ABC234"), attacker)).kind).toBe("refused")
    // The handoff is spent by the mismatch, so the real phone has to start again too.
    savePendingSignIn("ABC234")
    expect((await completeSignIn(link("ABC234"), vault)).kind).toBe("expired")
  })

  it("no answer, or an answer without a session, is a failure, not a retry", async () => {
    for (const answer of [() => Promise.reject(new TypeError("offline")), async () => Response.json({ handoff_id: HANDOFF })]) {
      localStorage.clear()
      const { vault } = await started()
      const fetchMock = vi.fn(answer)
      vi.stubGlobal("fetch", fetchMock)
      expect((await completeSignIn(link("ABC234"), vault)).kind).toBe("failed")
      expect(fetchMock).toHaveBeenCalledTimes(1)
    }
  })

  it("without its verifier (lost while the browser was open), the phone says so and calls nothing", async () => {
    savePendingSignIn("ABC234")
    const fetchMock = vi.fn()
    vi.stubGlobal("fetch", fetchMock)
    expect(await completeSignIn(link("ABC234"), createVerifierVault(memorySecureStore()))).toEqual({ kind: "failed", message: HANDOFF_LOST })
    expect(fetchMock).not.toHaveBeenCalled()
  })
})

describe("links the phone ignores, without calling Core", () => {
  let fetchMock: ReturnType<typeof vi.fn>
  beforeEach(() => { fetchMock = vi.fn(); vi.stubGlobal("fetch", fetchMock) })

  it("a link carrying a token, even with a valid handoff and code, is refused outright", async () => {
    const { vault } = await started()
    for (const extra of [{ access_token: "a" }, { refresh_token: "r" }] as Array<Record<string, string>>) {
      expect(parseHandoffLink(link("ABC234", extra), PRODUCTION_PROFILE)).toBeNull()
      expect((await completeSignIn(link("ABC234", extra), vault)).kind).toBe("invalid")
    }
    expect(loadPendingSignIn()?.code).toBe("ABC234")
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("a link naming an API this build doesn't approve is refused before the verifier is taken", async () => {
    const { vault, verifier } = await started()
    for (const api_base of ["https://other-app.up.railway.app", "https://api.gravitre.app", "https://anything.gravitre.app"]) {
      expect((await completeSignIn(link("ABC234", { api_base }), vault)).kind, api_base).toBe("invalid")
    }
    expect(fetchMock).not.toHaveBeenCalled()
    // Nothing was spent: the sign-in this phone started can still finish with the real link.
    expect(loadPendingSignIn()?.code).toBe("ABC234")
    expect(await vault.take()).toBe(verifier)
  })

  it("a link this phone didn't ask for", async () => {
    expect((await completeSignIn(link("ABC234"), createVerifierVault(memorySecureStore()))).kind).toBe("not_ours")
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("a link with another code: keeps waiting for the right one, verifier kept", async () => {
    const { vault, verifier } = await started()
    expect((await completeSignIn(link("ZZZ999"), vault)).kind).toBe("code_mismatch")
    expect(loadPendingSignIn()?.code).toBe("ABC234")
    expect(await vault.take()).toBe(verifier)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("a link after five minutes: the sign-in and its verifier are dropped", async () => {
    vi.useFakeTimers({ now: 1_000_000 })
    const { vault } = await started()
    vi.setSystemTime(1_000_000 + PENDING_TTL_MS + 1)
    expect((await completeSignIn(link("ABC234"), vault)).kind).toBe("expired")
    expect(loadPendingSignIn()).toBeNull()
    expect(await vault.take()).toBeNull()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("a malformed handoff id", async () => {
    const { vault } = await started()
    expect((await completeSignIn(link("ABC234", { handoff_id: "short" }), vault)).kind).toBe("invalid")
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
