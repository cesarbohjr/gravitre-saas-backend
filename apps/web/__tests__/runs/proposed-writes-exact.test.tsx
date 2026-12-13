// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApprovalBatchPanel } from "@/components/runs/approval-batch-panel"
import { ProposedWritesPanel } from "@/components/runs/proposed-writes-panel"
import { exactValue, readProposedWrites } from "@/lib/proposed-writes"
import type { ApprovalBatchView } from "@/types/api"

// Nexus review of 37bf98607 (#638 7677517316): exact values, node_id required, batch Reject under an
// unreadable seal, and the reason for a disabled Approve.

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let el: HTMLDivElement
beforeEach(() => { el = document.createElement("div"); document.body.append(el); root = createRoot(el) })
afterEach(() => { act(() => root.unmount()); el.remove() })

const write = (args: Record<string, unknown>, extra: Record<string, unknown> = {}) => ({
  node_id: "write_deal", invoke_action: "hubspot.update_deal", arguments: args, fingerprint: "a3f9c2e17b4d0e6f5a8b", ...extra,
})

describe("exact values", () => {
  it("a string is quoted and escaped, so it never looks like a number, null or a boolean", () => {
    expect(exactValue("123").text).toBe('"123"')
    expect(exactValue(123).text).toBe("123")
    expect(exactValue("null").text).toBe('"null"')
    expect(exactValue(null).text).toBe("null")
    expect(exactValue("true").text).not.toBe(exactValue(true).text)
    expect(exactValue("a\nb  c\t").text).toBe('"a\\nb  c\\t"')
    expect(exactValue('say "hi"').text).toBe('"say \\"hi\\""')
  })

  it("bidi controls, zero-width characters, odd spaces and a literal marker are made visible", () => {
    const rlo = exactValue("invoice‮txt.exe")
    expect(rlo).toEqual({ text: '"invoice⟦U+202E⟧txt.exe"', hidden: true })
    expect(exactValue("ab​c").text).toBe('"ab⟦U+200B⟧c"')
    expect(exactValue("a b").text).toBe('"a⟦U+00A0⟧b"')
    expect(exactValue("﻿x").text).toBe('"⟦U+FEFF⟧x"')
    expect(exactValue("⟦U+200B⟧").text).toBe('"⟦U+27E6⟧U+200B⟧"')
    expect(exactValue("plain text").hidden).toBe(false)
  })

  it("names and nested values are revealed too, and the write is flagged", () => {
    const r = readProposedWrites({ proposed_writes: [write({ "na‍me": "x", DEAL_ID: "9", tags: ["a⁦b"] })] })
    expect(r.state).toBe("ready")
    if (r.state !== "ready") return
    const w = r.writes[0]
    expect(w.hasHiddenCharacters).toBe(true)
    expect(w.fields.map((f) => f.key)).toContain("na⟦U+200D⟧me")
    expect(w.fields.find((f) => f.key === "tags")?.value).toBe('["a⟦U+2066⟧b"]')
    const clean = readProposedWrites({ proposed_writes: [write({ DEAL_ID: "9", stage: "won" })] })
    expect(clean.state === "ready" && clean.writes[0].hasHiddenCharacters).toBe(false)
  })

  it("a write without node_id, or the same write twice, is unreadable", () => {
    const { node_id: _drop, ...noNode } = write({ DEAL_ID: "9" })
    void _drop
    expect(readProposedWrites({ proposed_writes: [noNode] }).state).toBe("unreadable")
    expect(readProposedWrites({ proposed_writes: [write({ DEAL_ID: "9" }, { node_id: "  " })] }).state).toBe("unreadable")
    expect(readProposedWrites({ proposed_writes: [write({ DEAL_ID: "9" }), write({ DEAL_ID: "9" })] }).state).toBe("unreadable")
  })

  it("the panel keeps whitespace, labels the shortened fingerprint, and notes hidden characters", () => {
    const r = readProposedWrites({ proposed_writes: [write({ DEAL_ID: "9", note: "x‮y" })] })
    if (r.state !== "ready") throw new Error("expected ready")
    act(() => root.render(<ProposedWritesPanel writes={r.writes} writesKey={r.key} onShown={() => undefined} />))
    const dd = el.querySelector("[data-exact-value]")!
    expect(dd.className).toContain("whitespace-pre-wrap")
    expect(el.textContent).toContain('"x⟦U+202E⟧y"')
    expect(el.querySelector("[data-hidden-characters]")).not.toBeNull()
    expect(el.textContent).toContain("(shortened)")
    expect(el.querySelector('[aria-label^="Fingerprint, first 12 characters"]')).not.toBeNull()
  })
})

const BATCH = {
  batchId: "b1",
  items: [
    { itemKey: "i1", label: "Update deal 9001", status: "pending" },
    { itemKey: "i2", label: "Update deal 9002", status: "pending" },
  ],
} as unknown as ApprovalBatchView

const button = (name: RegExp, index = 0) =>
  [...el.querySelectorAll("button")].filter((b) => name.test(b.textContent ?? ""))[index] as HTMLButtonElement

describe("batch review when Approve is unavailable (unreadable writes)", () => {
  it("each item's Reject still works and an all-rejected batch can be submitted; Approve says why it is off", async () => {
    const onSubmit = vi.fn(async () => undefined)
    act(() => root.render(
      <>
        <p id="why">The exact changes didn&apos;t load.</p>
        <ApprovalBatchPanel batch={BATCH} approveDisabled approveDisabledReasonId="why" onSubmit={onSubmit} />
      </>,
    ))
    expect(button(/^Approve$/, 0).disabled).toBe(true)
    expect(button(/^Approve$/, 0).getAttribute("aria-describedby")).toBe("why")
    expect(button(/^Reject$/, 0).disabled).toBe(false)
    act(() => button(/^Reject$/, 0).click())
    act(() => button(/^Reject$/, 1).click())
    const submit = button(/Submit batch decisions/)
    expect(submit.disabled).toBe(false)
    await act(async () => submit.click())
    expect(onSubmit).toHaveBeenCalledWith([
      { itemKey: "i1", decision: "rejected" },
      { itemKey: "i2", decision: "rejected" },
    ])
  })

  it("an approval chosen before Approve went off is never submitted", async () => {
    const onSubmit = vi.fn(async () => undefined)
    act(() => root.render(<ApprovalBatchPanel batch={BATCH} onSubmit={onSubmit} />))
    act(() => button(/^Approve$/, 0).click())
    act(() => button(/^Reject$/, 1).click())
    act(() => root.render(<ApprovalBatchPanel batch={BATCH} approveDisabled onSubmit={onSubmit} />))
    const submit = button(/Submit batch decisions/)
    expect(submit.disabled).toBe(true)
    await act(async () => submit.click())
    expect(onSubmit).not.toHaveBeenCalled()
  })
})

// Nexus ACCEPT of af4723e1c, low follow-ups: an integer beyond 2^53 was rounded by JSON parsing, so it
// can't be shown as sealed; musical format controls (U+1D173–U+1D17A) render as nothing.
describe("follow-ups", () => {
  it("a whole number beyond 2^53, at any depth, makes the write unreadable; safe numbers are fine", () => {
    expect(readProposedWrites({ proposed_writes: [write({ DEAL_ID: "9", amount: 9007199254740993 })] }).state).toBe("unreadable")
    expect(readProposedWrites({ proposed_writes: [write({ DEAL_ID: "9", lines: [{ qty: 2 ** 60 }] })] }).state).toBe("unreadable")
    expect(readProposedWrites({ proposed_writes: [write({ DEAL_ID: "9", amount: 9007199254740991, rate: 1.5 })] }).state).toBe("ready")
  })
  it("musical format controls are revealed", () => {
    expect(exactValue("a\u{1D173}b\u{1D17A}").text).toBe('"a⟦U+1D173⟧b⟦U+1D17A⟧"')
  })
})
