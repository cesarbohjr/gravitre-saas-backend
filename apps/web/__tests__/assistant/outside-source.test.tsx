// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { expect, it } from "vitest"
import { AssistantSourceLinks } from "@/components/gravitre/assistant/assistant-source-links"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

it("a web page or a pack's record found with the documents opens at its words, never at an address Gravitre doesn't have", async () => {
  const host = document.body.appendChild(document.createElement("div"))
  const result = { results: [
    { title: "Market report", snippet: "Prices rose 4% in May.", url: "https://a.test/1", sourceId: "internet-0" }, // As answers saved before this recorded it.
    { title: "Invoice 12", snippet: "amount due: 40" },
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
