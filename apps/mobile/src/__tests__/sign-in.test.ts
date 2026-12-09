import { beforeEach, describe, expect, it, vi } from "vitest"
import { loadPendingSignIn, savePendingSignIn, PENDING_TTL_MS } from "@companion/session"
import { acceptAuthLink, connectPath } from "../lib/sign-in"

const link = (code: string) =>
  `gravitre://auth?access_token=a&refresh_token=r&org_id=org-1&code=${code}&api_base=https://evil.example&app_base=https://gravitre.app`

beforeEach(() => { localStorage.clear(); vi.useRealTimers() })

describe("mobile sign-in by code", () => {
  it("ignores a link this phone didn't ask for", () => {
    expect(acceptAuthLink(link("ABC234")).kind).toBe("not_ours")
  })

  it("ignores a link with another code and keeps waiting for the right one", () => {
    savePendingSignIn("ABC234")
    expect(acceptAuthLink(link("ZZZ999")).kind).toBe("code_mismatch")
    expect(loadPendingSignIn()?.code).toBe("ABC234")
  })

  it("refuses a link after five minutes", () => {
    vi.useFakeTimers({ now: 1_000_000 })
    savePendingSignIn("ABC234")
    vi.setSystemTime(1_000_000 + PENDING_TTL_MS + 1)
    expect(acceptAuthLink(link("ABC234")).kind).toBe("expired")
    expect(loadPendingSignIn()).toBeNull()
  })

  it("accepts the matching link once and never trusts an unknown API host", () => {
    savePendingSignIn("ABC234")
    const out = acceptAuthLink(link("ABC234"))
    expect(out.kind).toBe("signed_in")
    if (out.kind === "signed_in") expect(out.session.apiBase).not.toContain("evil.example")
    expect(acceptAuthLink(link("ABC234")).kind).toBe("not_ours")
  })

  it("authorizes on the mobile connect page with the code", () => {
    expect(connectPath("ABC234")).toBe("/mobile/connect?code=ABC234")
  })
})
