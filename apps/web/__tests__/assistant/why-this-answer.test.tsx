// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("next/link", () => ({
  default: ({ children, href, ...rest }: { children: React.ReactNode; href: string }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}))

const swr = vi.hoisted(() => ({ asked: [] as unknown[], answer: {} as Record<string, unknown> }))
vi.mock("swr", () => ({ default: (key: unknown) => (swr.asked.push(key), key ? { ...swr.answer, mutate: vi.fn() } : { mutate: vi.fn() }) }))

import { ApiError } from "@/lib/fetcher"
import { ExplainabilityPanel } from "@/components/gravitre/assistant/explainability-panel"
import { KnowledgeCitationCard } from "@/components/intelligence/knowledge-citation-card"
import { AssistantSourceLinks } from "@/components/gravitre/assistant/assistant-source-links"
import { RetrievalSummaryPanel } from "@/components/intelligence/retrieval-summary-panel"
import { DecisionTransparencyCard, answerMethodLabel } from "@/components/intelligence/decision-transparency-card"
import { parseContextSources } from "@/lib/context-sources"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let host: HTMLDivElement
let root: Root

beforeEach(() => {
  host = document.createElement("div")
  document.body.append(host)
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
})

async function render(node: React.ReactNode) {
  await act(async () => root.render(node))
}

/** Shape sent by the backend on the LIVE path (data-intelligence → contextSources). */
const streamed = {
  summary:
    "Used 2 documents from your knowledge and your conversation memory, and left out 1 out-of-date source.",
  used: [
    { name: "Pricing FAQ 2026", kind: "Your knowledge", freshness: "updated 2 hours ago", passages: ["p-1"] },
    { name: "Discount policy", kind: "Your knowledge", freshness: "updated 5 weeks ago", passages: ["p-2"] },
    { name: "Conversation and agent memory", kind: "Memory" },
  ],
  usedCount: 3,
  skipped: [{ reason: "out_of_date", label: "Out of date", count: 1 }],
  freshnessChecked: true,
}

describe("parseContextSources", () => {
  it("keeps a well-formed record and drops junk", () => {
    expect(parseContextSources(streamed)?.used).toHaveLength(3)
    expect(parseContextSources(null)).toBeNull()
    expect(parseContextSources({})).toBeNull()
    expect(parseContextSources({ used: [{ kind: "x" }], skipped: [{ label: "y", count: 0 }] })).toBeNull()
  })
})

describe("Why this answer?", () => {
  it("shows the plain summary, ranked sources with freshness, what was left out, and the help link", async () => {
    await render(
      <ExplainabilityPanel
        contextSources={parseContextSources(streamed)}
        contextExplanation={streamed.summary}
        toolInvocations={[]}
      />,
    )
    await act(async () => host.querySelector("button")!.click())
    const text = host.textContent ?? ""
    expect(text).toContain("Why this answer?")
    expect(text).toContain(streamed.summary)
    // The summary is not repeated when contextExplanation carries the same sentence.
    expect(text.split(streamed.summary).length - 1).toBe(1)
    expect(text).toContain("Sources")
    expect(text).toMatch(/Discount policy.*Also usedConversation and agent memory · Memory/)
    expect(text).toContain("Pricing FAQ 2026 · Your knowledge · updated 2 hours ago")
    expect(text).toContain("Left out")
    expect(text).toContain("Out of date (1)")
    expect(host.querySelector('a[href="/ai/help/context"]')?.textContent).toBe("How Gravitre uses your context")
  })

  it("renders nothing when there is nothing to explain", async () => {
    await render(<ExplainabilityPanel toolInvocations={[]} />)
    expect(host.textContent).toBe("")
  })
})

describe("Sources under a reply", () => {
  it("lists context sources even when no tool ran", async () => {
    await render(<AssistantSourceLinks invocations={[]} contextSources={parseContextSources(streamed)} />)
    const text = host.textContent ?? ""
    expect(text).toContain("2 sources")
    expect([...host.querySelectorAll("ul")].map((l) => [l.getAttribute("aria-label"), l.children.length])).toEqual([["Context used for this answer", 2], ["Also used", 1]])
    expect(text).toContain("Discount policy")
    expect(host.querySelector('a[href="/ai/help/context"]')).toBeTruthy()
  })

  it("never calls something a source that doesn't open at a passage", async () => {
    await render(<AssistantSourceLinks invocations={[]} contextSources={parseContextSources({ ...streamed, used: [streamed.used[2], { name: "Industry report", kind: "Web" }] })} />)
    expect(host.querySelector("summary")?.textContent).toMatch(/Also used 2$/)
    expect(host.querySelector("summary")?.textContent).not.toMatch(/source/i)
    expect(host.querySelectorAll("li button").length).toBe(0)
  })

  it("lists a found web page under Also used, and a searched document under Sources", async () => {
    const found = (toolName: string, row: object) => ({ toolCallId: toolName, toolName, state: "result", args: {}, result: { results: [row] } }) as never
    await render(
      <AssistantSourceLinks
        invocations={[found("searchWeb", { title: "Industry page", url: "https://example.com/a" }), found("searchKnowledgeBase", { title: "Returns policy", sourceId: "s-1", passageId: "p-9" })]}
        contextSources={null}
      />,
    )
    expect(host.querySelector("summary")?.textContent).toMatch(/1 source$/)
    expect(host.textContent).toMatch(/Returns policy.*Also used.*Industry page/)
    expect(host.querySelector('a[href="https://example.com/a"]')).toBeTruthy()
  })

  it("stays hidden with no tools and no context", async () => {
    await render(<AssistantSourceLinks invocations={[]} contextSources={null} />)
    expect(host.textContent).toBe("")
  })
})

describe("plain language, no internal ids", () => {
  it("retrieval summary shows counts, never assignment or memory segment ids", async () => {
    await render(
      <RetrievalSummaryPanel
        summary={{
          domain: "sales_ops",
          sources_searched: 6,
          sources_used: 2,
          retrieval_score: 0.7,
          knowledge_graph_used: true,
          assignment_ids_used: ["9f2c1a7b-1111-2222-3333-444455556666"],
          memory_segments_used: ["seg_abc123", "seg_def456"],
        }}
      />,
    )
    const text = host.textContent ?? ""
    expect(text).not.toMatch(/9f2c1a7b|seg_abc123|Memory segments|Assignments:|Retrieval effectiveness|Knowledge graph/)
    expect(text).toContain("What was searched")
    expect(text).toContain("Used 1 assigned knowledge source.")
    expect(text).toContain("Used 2 saved memories.")
  })

  it("retrieval summary says nothing when nothing was recorded", async () => {
    await render(<RetrievalSummaryPanel summary={{}} />)
    expect(host.textContent).toBe("")
  })

  it("decision card has no runtime or learning jargon", async () => {
    expect(answerMethodLabel("heuristic")).toBe("Built-in rules")
    expect(answerMethodLabel("something_internal")).toBeNull()
    await render(
      <DecisionTransparencyCard
        envelope={{ runtime_status: "heuristic", decision_type: "knowledge_lookup", confidence: 0.6 }}
      />,
    )
    const text = host.textContent ?? ""
    expect(text).not.toMatch(/Heuristic runtime|Learning confidence|Decision transparency|knowledge_lookup/)
    expect(text).toContain("Built-in rules")
    expect(text).toContain("knowledge lookup")
  })
})

describe("a cited document opens the passage it was used for", () => {
  const sources = parseContextSources({ summary: "Used 1 document.", used: [{ name: "Refunds", kind: "Your knowledge", passages: ["p 1", "p2"] }, { name: "a.test", kind: "Web" }], skipped: [] })
  const press = (name: string) => act(async () => [...document.querySelectorAll("button")].find((b) => b.textContent === name)!.click())

  it("shows its exact text, its place and each passage used", async () => {
    swr.answer = { data: { text: "Within 30 days.", document_title: "Refunds", source_title: "Handbook", source_id: "s", position: 2, passages: 9 } }
    await render(<AssistantSourceLinks invocations={[]} contextSources={sources} />)
    expect([...document.querySelectorAll("button")].map((b) => b.textContent)).not.toContain("a.test")
    swr.asked.length = 0
    await press("Refunds")
    expect(swr.asked).toContain("/api/rag/passages/p%201")
    expect(document.body.textContent).toContain("Within 30 days.")
    expect(document.body.textContent).toContain("Passage 2 of 9 in Handbook")
    await press("Passage used 2")
    expect(swr.asked).toContain("/api/rag/passages/p2")
  })

  it("says when it is gone, and offers another try when it only failed", async () => {
    swr.answer = { error: new ApiError("no", 404) }
    await render(<AssistantSourceLinks invocations={[]} contextSources={sources} />)
    await press("Refunds")
    expect(document.body.textContent).toContain("changed or been removed")
    expect(document.body.textContent).not.toContain("Try again")
    swr.answer = { error: new ApiError("no", 503) }
    await press("Passage used 2")
    expect(document.body.textContent).toContain("Try again")
  })

  it("a web page, an app's record and a library article open at what was read, and memory doesn't", async () => {
    const used = [
      { name: "Rates", kind: "Web", texts: ["4.5% in May"], url: "https://a.test/1" },
      { name: "Rates", kind: "Web", texts: ["5% in June"], url: "https://a.test/2" },
      { name: "Records from your connected tools", kind: "Connected tools", texts: ["Acme has 3 open deals."] },
      { name: "FTC", kind: "Gravitre library", texts: ["Rule one", "Rule two"], url: "javascript:alert(1)" },
      { name: "Memory", kind: "Memory" },
    ]
    swr.answer = {}
    swr.asked.length = 0
    await render(<AssistantSourceLinks invocations={[]} contextSources={parseContextSources({ summary: "", used, skipped: [] })} />)
    expect(host.textContent).toContain("4 sources")
    await press("FTC")
    expect(document.querySelector("blockquote")!.textContent).toBe("Rule one")
    expect(document.body.textContent).not.toContain("Open page")
    await press("Passage used 2")
    expect(document.querySelector("blockquote")!.textContent).toBe("Rule two")
    await press("Close")
    await press("Records from your connected tools")
    expect(document.querySelector("blockquote")!.textContent).toBe("Acme has 3 open deals.")
    await press("Close")
    await press("Rates")
    expect(document.querySelector("blockquote")!.textContent).toBe("4.5% in May")
    expect([...document.querySelectorAll("a")].find((a) => a.textContent === "Open page")!.getAttribute("href")).toBe("https://a.test/1")
    expect(swr.asked.filter((k) => k)).toEqual([])
  })

  it("a page found by a web search opens at the text that was found", async () => {
    const found = { toolCallId: "t", toolName: "searchWeb", state: "result", args: {}, result: { results: [{ title: "Rates", url: "https://a.test/1", snippet: "4.5% in May" }, { title: "Empty", url: "https://a.test/2" }] } }
    await render(<AssistantSourceLinks invocations={[found as never]} />)
    expect(host.textContent).toContain("1 source")
    await press("Rates")
    expect(document.querySelector("blockquote")!.textContent).toBe("4.5% in May")
  })

  it("a library article on the answer's card opens too", async () => {
    await render(<KnowledgeCitationCard citations={[{ citation: "FTC", text: "Rule one", web_link: "https://ftc.test" }]} />)
    expect(host.textContent).not.toMatch(/pack/i)
    await press("FTC")
    expect(document.querySelector("blockquote")!.textContent).toBe("Rule one")
  })
})
