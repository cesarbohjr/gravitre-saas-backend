// What an answer's sources line counts: a source opens at a passage; the rest is counted apart.
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import vm from "node:vm"

const source = readFileSync(new URL("../sidepanel.js", import.meta.url), "utf8")
const start = source.indexOf("function sourcesLine(")
const page = { h: (tag, props, ...kids) => kids.flat(9).filter((k) => typeof k === "string").join(""), gvBadge: () => null }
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
