import { describe, expect, it } from "vitest"
import { inboxItems, inboxTarget, type InboxRow } from "../lib/inbox"

const row = (id: string, more: Partial<InboxRow> = {}): InboxRow => ({ id, type: "system", title: "Your business briefing is ready", body: "4 things stood out.", url: "/intelligence/briefing", is_read: false, created_at: "2027-01-02T01:00:00Z", ...more })

describe("shared notifications", () => {
  it("shows a repeated message once, and reads all of its copies", () => {
    const items = inboxItems([row("a", { is_read: true }), row("b"), row("c", { title: "Run failed" })])
    expect(items.map((i) => [i.title, i.ids, i.unread])).toEqual([["Your business briefing is ready", ["a", "b"], true], ["Run failed", ["c"], true]])
  })
  it("says no internal id", () => {
    expect(inboxItems([row("a", { title: "7f3b2c1a-1111-4222-8333-944455556666 is waiting" })])[0].title).not.toMatch(/7f3b/)
  })
  it("opens what the apps have themselves, and the rest on the website", () => {
    expect(inboxTarget(row("a"))).toEqual({ kind: "briefing" })
    expect(inboxTarget(row("a", { url: "/approvals", entity_type: "approval", entity_id: "ap-1" }))).toEqual({ kind: "approvals", select: "ap-1" })
    expect(inboxTarget(row("a", { url: "/approvals", entity_type: "operator", entity_id: "op-1" }))).toEqual({ kind: "approvals", select: null })
    expect(inboxTarget(row("a", { url: "/approvals?id=run-9", entity_type: "workflow_run", entity_id: "run-9" }))).toEqual({ kind: "approvals", select: "run-9" })
    expect(inboxTarget(row("a", { url: "/assignments" }))).toEqual({ kind: "assignments", select: null })
    expect(inboxTarget(row("a", { url: "/assignments/job-1?tab=result" }))).toEqual({ kind: "assignments", select: "job-1" })
    expect(inboxTarget(row("a", { url: "/assignments/new" }))).toEqual({ kind: "web", path: "/assignments/new" })
    expect(inboxTarget(row("a", { url: "/goals/g-1" }))).toEqual({ kind: "web", path: "/goals/g-1" })
    expect(inboxTarget(row("a", { url: null }))).toBeNull()
  })
})
