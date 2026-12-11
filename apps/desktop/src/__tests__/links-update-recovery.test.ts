// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest"
import { safeLink } from "../lib/links"
import { listUnconfirmed, markUnconfirmed, reconcile, reconciledText, scopeKey, UNCONFIRMED_TTL_MS } from "../lib/recovery"
import { updatePlan } from "../lib/update"
import type { Approval } from "@web/components/approvals/decision-queue/model"

const APP = "https://gravitre.app"
const scope = { orgId: "org_a", environment: "staging" }

describe("safeLink", () => {
  it("opens Gravitre paths on the session's web app, tagged with its workspace", () => {
    expect(safeLink(APP, "/runs/r1?tab=steps", scope)?.url).toBe("https://gravitre.app/runs/r1?tab=steps&ws=org_a&env=staging")
    expect(safeLink(APP, "https://eu.gravitre.app/ai", scope)?.gravitre).toBe(true)
  })

  it("lets ordinary https links through untagged", () => {
    expect(safeLink(APP, "https://app.hubspot.com/contacts/1", scope)).toEqual({ url: "https://app.hubspot.com/contacts/1", gravitre: false })
  })

  it.each([
    "javascript:alert(1)",
    "file:///etc/passwd",
    "data:text/html,<b>x</b>",
    "gravitre://auth?access_token=x&org_id=y",
    "http://example.com/plain",
    "https://user:pass@gravitre.app.evil.example/",
    "https://gravitre.app@evil.example/",
    "//evil.example/path",
    "/runs/\u0000x",
    "",
  ])("refuses %s", (target) => {
    expect(safeLink(APP, target, scope)).toBeNull()
  })

  it("never resolves a path against an unsafe app base", () => {
    expect(safeLink("javascript:alert(1)", "/home")?.url).toBe("https://gravitre.app/home")
    expect(safeLink("http://localhost:3000", "/home")?.url).toBe("http://localhost:3000/home")
  })
})

describe("updatePlan", () => {
  const release = (version: string, minimum: string | null = null, notes: string | null = null) => ({ version, minimum, notes })
  it("tells available from required from current", () => {
    expect(updatePlan("0.4.1", release("0.5.0"), APP)).toEqual({ kind: "available", version: "0.5.0", notesUrl: null })
    expect(updatePlan("0.4.1", release("0.6.0", "0.5.0"), APP)).toMatchObject({ kind: "required", minimum: "0.5.0" })
    expect(updatePlan("0.5.0", release("0.5.0"), APP)).toEqual({ kind: "current" })
  })
  it("says nothing it can't back up", () => {
    expect(updatePlan(null, release("0.5.0"), APP)).toEqual({ kind: "unknown" })
    expect(updatePlan("0.4.1", null, APP)).toEqual({ kind: "unknown" })
    expect(updatePlan("0.4.1", release("latest"), APP)).toEqual({ kind: "unknown" })
  })
  it("drops release notes links that aren't safe", () => {
    expect(updatePlan("0.4.1", release("0.5.0", null, "javascript:alert(1)"), APP)).toMatchObject({ notesUrl: null })
    expect(updatePlan("0.4.1", release("0.5.0", null, "https://github.com/x/releases/v0.5.0"), APP)).toMatchObject({
      notesUrl: "https://github.com/x/releases/v0.5.0",
    })
  })
})

describe("unconfirmed decisions", () => {
  afterEach(() => localStorage.clear())
  const approval = (id: string, status: Approval["status"], reviewedBy: string | null = null) =>
    ({ id, title: id, status, reviewedBy }) as unknown as Approval

  it("keeps each workspace's entries apart", () => {
    markUnconfirmed(scopeKey("org_a", "production"), { id: "apr_1", title: "Send invoice" })
    expect(listUnconfirmed(scopeKey("org_b", "production"))).toEqual([])
    expect(listUnconfirmed(scopeKey("org_a", "staging"))).toEqual([])
    expect(listUnconfirmed(scopeKey("org_a", "production")).map((e) => e.id)).toEqual(["apr_1"])
  })

  it("settles only from Core's lists, and keeps what Core lists nowhere", () => {
    const key = scopeKey("org_a", "production")
    markUnconfirmed(key, { id: "apr_done", title: "Send invoice" })
    markUnconfirmed(key, { id: "apr_wait", title: "Update deal" })
    markUnconfirmed(key, { id: "apr_gone", title: "Close ticket" })
    const result = reconcile(key, [approval("apr_wait", "pending")], [approval("apr_done", "approved", "Dana")])
    expect(reconciledText(result)).toEqual([
      "Your earlier decision on Send invoice is confirmed: Core recorded it as approved by Dana.",
      "Update deal still shows as waiting. Gravitre couldn't confirm your earlier decision, so check it before deciding again.",
    ])
    expect(listUnconfirmed(key).map((e) => e.id)).toEqual(["apr_wait", "apr_gone"])
    // Said once: the next load doesn't repeat it, and the entry stays until history settles it.
    expect(reconcile(key, [approval("apr_wait", "pending")], [])).toEqual({ decided: [], waiting: [] })
    expect(reconciledText(reconcile(key, [], [approval("apr_wait", "rejected", "Lee")]))).toEqual([
      "Update deal was decided in Core: rejected by Lee.",
    ])
  })

  it("forgets an entry after a week", () => {
    const key = scopeKey("org_a", "production")
    markUnconfirmed(key, { id: "apr_old", title: "Old" }, 0)
    expect(listUnconfirmed(key, UNCONFIRMED_TTL_MS + 1)).toEqual([])
  })
})

describe("Manage on web: MSP Clients", () => {
  it("opens Settings › Clients tagged with the session's workspace, like every other web link", async () => {
    const { WEB_LINKS } = await import("../views/Settings")
    expect(WEB_LINKS.map((l) => l.path)).toContain("/settings/clients")
    for (const link of WEB_LINKS) {
      const url = new URL(safeLink(APP, link.path, scope)!.url)
      expect(url.origin).toBe(APP)
      expect(url.searchParams.get("ws")).toBe("org_a")
      expect(url.searchParams.get("env")).toBe("staging")
    }
  })
})
