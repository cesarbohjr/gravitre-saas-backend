import { renderToStaticMarkup } from "react-dom/server"
import { expect, it } from "vitest"
import { ContextSourcesList } from "@/components/gravitre/assistant/explainability-panel"

it("doesn't put documents that weren't listed under Also used", () => {
  const used = [{ name: "Returns policy", kind: "Your knowledge", passages: ["p-1"] }, { name: "Memory", kind: "Memory" }]
  const html = renderToStaticMarkup(<ContextSourcesList sources={{ summary: "", used, usedCount: 5, skipped: [] }} />)
  expect(html).toMatch(/Also used.*<\/ul><\/div><p[^>]*>and 3 more that this answer used<\/p>/)
})
