// What an answer's sources line counts: a source opens at a passage; the rest is counted apart.
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import vm from "node:vm"

const source = readFileSync(new URL("../sidepanel.js", import.meta.url), "utf8")
const start = source.indexOf("function sourcesLine(")
const page = { h: (tag, props, ...kids) => kids.flat(9).filter((k) => typeof k === "string").join(""), gvBadge: () => null, sourceRow: () => null }
vm.createContext(page)
vm.runInContext(source.slice(start, source.indexOf("\n}\n", start) + 2), page)
const doc = (n) => ({ name: `Doc ${n}`, kind: "Your knowledge", passages: [`p-${n}`] })
const docs = (n) => Array.from({ length: n }, (_, i) => doc(i))

test("memory is not counted as a source", () => {
  assert.equal(page.sourcesLine({ used: [doc(1), { name: "Memory", kind: "Memory" }], usedCount: 2, skipped: [{ count: 1 }] }), "1 source · 1 also used · 1 left out")
  assert.equal(page.sourcesLine({ used: [{ name: "Memory", kind: "Memory" }] }), "1 also used")
})

test("sources that weren't sent are only said to be more", () => {
  assert.equal(page.sourcesLine({ used: docs(8), usedCount: 11 }), "8 sources · 3 more")
})

test("a source opens at what was read; a document is asked for only then, in this workspace", async () => {
  const asked = []
  const from = source.indexOf("function sourceRow(")
  const row = {
    state: { orgId: "o1" },
    h: (tag, props, ...kids) => ({ tag, props, kids: kids.flat(9).filter(Boolean) }),
    gvSet: (el, ...kids) => (el.kids = kids.flat(9).filter(Boolean)),
    errorLine: (text) => text,
    gvSend: async (m) => (asked.push(m), m.id === "gone" ? { ok: false, error: "This passage has changed" } : { ok: true, text: "Within 30 days." }),
  }
  vm.createContext(row)
  vm.runInContext(source.slice(from, source.indexOf("\n}\n", from) + 2), row)
  const openIt = async (u) => {
    const el = row.sourceRow(u)
    el.props.ontoggle({ currentTarget: { open: true } })
    await new Promise((r) => setTimeout(r, 0))
    return el.kids[1].kids
  }
  assert.equal(row.sourceRow({ name: "Memory", kind: "Memory" }).tag, "div")
  const web = await openIt({ name: "Rates", kind: "Web", texts: ["4.5% in May"], url: "https://a.test/1" })
  assert.equal(web[0].kids[0], "4.5% in May")
  assert.equal(web[1].props.href, "https://a.test/1")
  assert.deepEqual(asked, [])
  const refunds = { name: "Refunds", kind: "Your knowledge", passages: ["p1"] }
  const doc = await openIt(refunds)
  row.sourceRow(refunds) // Drawn again while it's open: what was read is kept.
  assert.equal(doc[0].kids[0], "Within 30 days.")
  assert.deepEqual(JSON.parse(JSON.stringify(asked)), [{ type: "GET_PASSAGE", id: "p1", orgId: "o1" }])
  assert.equal((await openIt({ name: "Old", kind: "Your knowledge", passages: ["gone"] }))[0], "This passage has changed")
})
