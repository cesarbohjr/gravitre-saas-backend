// @vitest-environment jsdom
import { act, useState } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { ProposedWritesPanel } from "@/components/runs/proposed-writes-panel"
import { proposedWritesGateClosed, readProposedWrites } from "@/lib/proposed-writes"

// F1b option a (#638 7675525840): the approver sees each exact write before Approve can be used.
// Shape from Core's gate_write_seal.proposed_writes (claude/magical-lovelace-b9p1wg).
const CONTEXT = {
  node_id: "gate",
  proposed_writes: [
    {
      node_id: "write_deal",
      invoke_action: "hubspot.update_deal",
      arguments: { DEAL_ID: "9001", DEAL_PROPERTIES: { dealstage: "closedwon", amount: 1200 }, connector_id: "conn_1" },
      fingerprint: "a3f9c2e17b4d0e6f5a8b9c0d1e2f3a4b",
    },
  ],
}

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let el: HTMLDivElement
beforeEach(() => { el = document.createElement("div"); document.body.append(el); root = createRoot(el) })
afterEach(() => { act(() => root.unmount()); el.remove() })

describe("reading proposed writes", () => {
  it("splits the record, the sealed fields and provider routing; shortens the fingerprint", () => {
    const r = readProposedWrites(CONTEXT)
    expect(r.state).toBe("ready")
    if (r.state !== "ready") return
    const [w] = r.writes
    expect(w.action).toBe("hubspot.update_deal")
    expect(w.target).toEqual([{ key: "DEAL_ID", value: '"9001"' }])
    expect(w.fields).toEqual([{ key: "DEAL_PROPERTIES", value: '{"dealstage":"closedwon","amount":1200}' }])
    expect(w.routing).toEqual([{ key: "connector_id", value: '"conn_1"' }])
    expect(w.fingerprintShort).toBe("a3f9c2e17b4d")
  })

  it("no proposed writes: unchanged (none); anything not fully readable blocks Approve", () => {
    expect(readProposedWrites({ node_id: "gate" })).toEqual({ state: "none" })
    expect(readProposedWrites(undefined)).toEqual({ state: "none" })
    for (const bad of [[], "x", [{ invoke_action: "a", arguments: {} , fingerprint: "f" }], [{ invoke_action: "a", arguments: { x: 1 } }], [{ arguments: { x: 1 }, fingerprint: "f" }], [null]]) {
      expect(readProposedWrites({ proposed_writes: bad }).state).toBe("unreadable")
    }
  })

  it("says which values came with the event, and blocks Approve when that can't be read", () => {
    const write = { ...CONTEXT.proposed_writes[0], from_event: ["deal_id", "properties.renewal_tier"] }
    const r = readProposedWrites({ proposed_writes: [write] })
    if (r.state !== "ready") throw new Error(r.state)
    act(() => root.render(<ProposedWritesPanel writes={r.writes} writesKey={r.key} onShown={() => {}} />))
    expect(el.querySelector("[data-from-event]")?.textContent).toMatch(/event or person that started this run: Deal ID, Renewal tier\. Check them/i)
    expect(readProposedWrites({ proposed_writes: [{ ...write, from_event: "deal_id" }] }).state).toBe("unreadable")
    act(() => root.render(<ProposedWritesPanel writes={(readProposedWrites(CONTEXT) as typeof r).writes} writesKey="k" onShown={() => {}} />))
    expect(el.querySelector("[data-from-event]")).toBeNull()
  })

  it("gate: closed until these exact writes were shown; a different set closes it again", () => {
    const r = readProposedWrites(CONTEXT)
    expect(proposedWritesGateClosed({ state: "none" }, null)).toBe(false)
    expect(proposedWritesGateClosed({ state: "unreadable" }, "anything")).toBe(true)
    expect(proposedWritesGateClosed(r, null)).toBe(true)
    if (r.state !== "ready") return
    expect(proposedWritesGateClosed(r, r.key)).toBe(false)
    const changed = readProposedWrites({ proposed_writes: [{ ...CONTEXT.proposed_writes[0], fingerprint: "ffff0000ffff0000" }] })
    expect(proposedWritesGateClosed(changed, r.key)).toBe(true)
  })
})

describe("approve is unavailable until the writes have rendered", () => {
  function Gate() {
    const reading = readProposedWrites(CONTEXT)
    const [shown, setShown] = useState<string | null>(null)
    const closed = proposedWritesGateClosed(reading, shown)
    return (
      <div>
        {reading.state === "ready" ? <ProposedWritesPanel writes={reading.writes} writesKey={reading.key} onShown={setShown} /> : null}
        <button data-review-cta="approve" disabled={closed}>Approve and continue</button>
      </div>
    )
  }

  it("renders action, record, fields and fingerprint, and only then enables Approve", () => {
    const seen: Array<{ panel: boolean; enabled: boolean }> = []
    const observer = new MutationObserver(() => {
      const button = el.querySelector("button")
      if (button) seen.push({ panel: Boolean(el.querySelector("[data-proposed-write]")), enabled: !button.disabled })
    })
    observer.observe(el, { childList: true, subtree: true, attributes: true })
    act(() => root.render(<Gate />))
    observer.disconnect()
    const text = el.textContent ?? ""
    for (const s of ["hubspot.update_deal", "DEAL_ID", "9001", "DEAL_PROPERTIES", "closedwon", "a3f9c2e17b4d"]) expect(text).toContain(s)
    expect((el.querySelector("button") as HTMLButtonElement).disabled).toBe(false)
    expect(seen.some((s) => s.enabled && !s.panel), "Approve was enabled while the writes were not on screen").toBe(false)
  })
})
