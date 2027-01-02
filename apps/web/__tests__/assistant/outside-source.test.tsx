// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { expect, it } from "vitest"
import { ResearchCascadePanel } from "@/components/gravitre/assistant/research-cascade-panel"
import { AssistantSourceLinks } from "@/components/gravitre/assistant/assistant-source-links"
import { ExplainabilityPanel } from "@/components/gravitre/assistant/explainability-panel"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

it("a web page or a pack's record found with the documents opens at its words, never at an address Gravitre doesn't have", async () => {
  const host = document.body.appendChild(document.createElement("div"))
  const result = { results: [
    { title: "Market report", snippet: "Prices rose 4% in May.", url: "https://a.test/1", sourceId: "internet-0" }, // As answers saved before this recorded it.
    { title: "Invoice 12", snippet: "amount due: 40", sourceId: "pack-catalog-0" }, // As saved before, too.
  ] }
  await act(async () => createRoot(host).render(<AssistantSourceLinks invocations={[{ toolName: "searchKnowledgeBase", state: "result", result } as never]} />))
  expect(host.querySelector("summary")?.textContent).toContain("2 sources")
  expect(host.innerHTML).not.toContain("/sources/")
  const press = (name: string) => act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent === name)!.click())
  await press("Market report")
  const dialog = () => document.querySelector('[role="dialog"]')!
  expect(dialog().querySelector("blockquote")?.textContent).toBe("Prices rose 4% in May.")
  expect(dialog().querySelector("a")?.getAttribute("href")).toBe("https://a.test/1")
  await act(async () => dialog().dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })))
  await press("Invoice 12")
  expect(dialog().querySelector("blockquote")?.textContent).toBe("amount due: 40")
  expect(dialog().querySelector("a")).toBeNull()
})

it("every source is listed, and a memory is background, not a link", async () => {
  const host = document.body.appendChild(document.createElement("div"))
  const documents = Array.from({ length: 8 }, (_, i) => ({ title: `Doc ${i}`, passageId: `p${i}`, snippet: "x" }))
  const result = { results: [...documents, { title: "Market report", snippet: "4%", url: "https://a.test/1", kind: "internet" }, { title: "agent_memory", snippet: "a", kind: "memory" }, { title: "agent_memory", snippet: "b", sourceId: "memory:m1" }] }
  await act(async () => createRoot(host).render(<AssistantSourceLinks invocations={[{ toolName: "searchKnowledgeBase", state: "result", result } as never]} />))
  expect(host.querySelector("summary")?.textContent).toContain("9 sources")
  expect([...host.querySelectorAll("li button")].at(-1)?.textContent).toBe("Market report")
  expect(host.textContent?.match(/Agent memory/g)).toHaveLength(1)
  expect(host.textContent).not.toContain("agent_memory")
  expect([...host.querySelectorAll("li a")]).toHaveLength(0)
})

it("a source named in the Research panel opens, and one that can't isn't named", async () => {
  const host = document.body.appendChild(document.createElement("div"))
  const top_sources = [
    { source_name: "Handbook", passage_id: "p1", score: 0.8, source_type: "knowledge" },
    { source_name: "Market report", text: "Prices rose 4%.", url: "https://a.test/1" },
    { source_name: "agent_memory", source_type: "memory" },
    { source_name: "Bad", url: "javascript:alert(1)" },
  ]
  await act(async () => createRoot(host).render(<ResearchCascadePanel cascade={{ source_count: 4, source_breakdown: { knowledge: 1, memory: 1 }, top_sources }} />))
  expect([...host.querySelectorAll("li button")].map((b) => b.textContent)).toEqual(["Handbook", "Market report"])
  expect(host.querySelectorAll("li")).toHaveLength(2)
  expect(host.textContent).toContain("Agent memory · 1")
  await act(async () => host.querySelectorAll<HTMLButtonElement>("li button")[1].click())
  expect([...document.querySelectorAll('[role="dialog"] blockquote')].at(-1)?.textContent).toBe("Prices rose 4%.")
})

it("every source named in Why this answer opens, and one the searches didn't find isn't named", async () => {
  const host = document.body.appendChild(document.createElement("div"))
  const result = { results: [
    { title: "Handbook", passageId: "p1", snippet: "x", relevance: 0.9 },
    { title: "Market report", snippet: "Prices rose 4%.", url: "https://a.test/1", kind: "internet", relevance: 0.8 },
    { title: "agent_memory", kind: "memory" },
  ] }
  const explanation = {
    summary: "Summary.",
    evidence: [{ label: "Handbook", kind: "rag" }, { label: "Market report", kind: "rag" }, { label: "Lost plan", kind: "rag" }],
    sources_used: [{ name: "Handbook", type: "rag" }, { name: "Lost plan", type: "rag" }, { name: null, type: "rag" }],
  }
  const invocation = { toolCallId: "1", toolName: "searchKnowledgeBase", state: "result", args: {}, result } as never
  await act(async () => createRoot(host).render(<ExplainabilityPanel explanation={explanation} toolInvocations={[invocation]} />))
  await act(async () => host.querySelector<HTMLButtonElement>("#why-this-answer")!.click())
  await act(async () => [...host.querySelectorAll("button")].find((b) => b.id !== "why-this-answer" && b.getAttribute("aria-expanded") === "false")!.click())
  const opens = [...host.querySelectorAll("li button")].map((b) => b.textContent)
  expect(opens.filter((name) => name === "Handbook")).toHaveLength(3) // The search, the evidence, and what was weighed.
  expect(opens.filter((name) => name === "Market report")).toHaveLength(2)
  for (const name of ["Handbook", "Market report"]) expect(host.textContent!.split(name)).toHaveLength(opens.filter((o) => o === name).length + 1)
  expect(host.textContent).toContain("90% match")
  expect(host.textContent).not.toMatch(/Lost plan|agent_memory|\brag\b/)
  await act(async () => [...host.querySelectorAll<HTMLButtonElement>("li button")].find((b) => b.textContent === "Market report")!.click())
  expect([...document.querySelectorAll('[role="dialog"] blockquote')].at(-1)?.textContent).toBe("Prices rose 4%.")
})

it("sources that share a name open at every passage found under it, not only the first", async () => {
  const host = document.body.appendChild(document.createElement("div"))
  const result = { results: [{ title: "Notes", snippet: "First words." }, { title: "Notes", snippet: "Other words." }, { title: "Plan", passageId: "a1" }, { title: "Plan", passageId: "b7" }] }
  const evidence = ["Notes", "Notes", "Plan", "Plan"].map((label) => ({ label, kind: "rag" }))
  const invocation = { toolCallId: "1", toolName: "searchKnowledgeBase", state: "result", result } as never
  await act(async () => createRoot(host).render(<ExplainabilityPanel explanation={{ summary: "S.", evidence }} toolInvocations={[invocation]} />))
  await act(async () => host.querySelector<HTMLButtonElement>("#why-this-answer")!.click())
  const names = [...host.querySelectorAll<HTMLButtonElement>('ul[aria-label="Evidence"] button')]
  expect(names.map((b) => b.textContent)).toEqual(["Notes", "Plan"])
  await act(async () => names[0].click())
  const dialog = [...document.querySelectorAll('[role="dialog"]')].at(-1)!
  expect(dialog.querySelector("blockquote")?.textContent).toBe("First words.")
  await act(async () => [...dialog.querySelectorAll("button")].find((b) => b.textContent === "Passage used 2")!.click())
  expect(dialog.querySelector("blockquote")?.textContent).toBe("Other words.")
})
