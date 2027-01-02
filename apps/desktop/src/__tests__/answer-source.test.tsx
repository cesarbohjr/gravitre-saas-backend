// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { AnswerSource } from "../lib/answer-source"
import { ApiError } from "../lib/api"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let host: HTMLDivElement
beforeEach(() => { host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
afterEach(() => { act(() => root.unmount()); host.remove() })
const openPage = vi.fn()
const show = async (source: object, passage = vi.fn(async (id: string) => `text of ${id}`)) => {
  await act(async () => root.render(<AnswerSource source={{ name: "N", kind: "K", ...source }} passage={passage} openPage={openPage} />))
  return passage
}
const press = (text: string) => act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent!.includes(text))!.click())
const quotes = () => [...host.querySelectorAll("blockquote")].map((q) => q.textContent)

it("reads a document's passages only when it is opened", async () => {
  const passage = await show({ passages: ["p1", "p2"] })
  expect(passage).not.toHaveBeenCalled()
  await press("N")
  expect(quotes()).toEqual(["text of p1", "text of p2"])
})

it("says when the document can't be read any more", async () => {
  await show({ passages: ["p1"] }, vi.fn(async () => { throw new ApiError("no", 404) }))
  await press("N")
  expect(host.querySelector('[role="alert"]')!.textContent).toContain("changed or been removed")
  expect(quotes()).toEqual([])
})

it("shows what a web page said and opens the page", async () => {
  const passage = await show({ texts: ["4.5% in May"], url: "https://a.test/1" })
  await press("N")
  expect(quotes()).toEqual(["4.5% in May"])
  await press("Open page")
  expect(openPage).toHaveBeenCalledWith("https://a.test/1")
  expect(passage).not.toHaveBeenCalled()
})

it("memory has nothing to open", async () => {
  await show({})
  expect(host.querySelector("button")).toBeNull()
})
