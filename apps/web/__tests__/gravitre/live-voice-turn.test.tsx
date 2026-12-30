// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, expect, it } from "vitest"

import { LiveVoiceTurnRow } from "@/components/gravitre/assistant/live-voice-turn"
import { liveVoiceTurn, type LiveVoiceTurn } from "@/lib/voice-live-turn"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
let host: HTMLDivElement
beforeEach(() => {
  host = document.body.appendChild(document.createElement("div"))
  root = createRoot(host)
})
afterEach(async () => {
  await act(async () => {
    liveVoiceTurn.set(null)
    root.unmount()
  })
  document.body.innerHTML = ""
})
const show = (what: React.ReactNode) => act(async () => root.render(what))
const turn = (value: LiveVoiceTurn | null) => act(async () => liveVoiceTurn.set(value))
const asked = { conversationId: "c1", said: "How is my goal doing?" }

it("shows what was asked, then the answer as it grows, and nothing once it's over", async () => {
  await show(<LiveVoiceTurnRow conversationId="c1" assistantLabel="Friendly Assistant" />)
  expect(host.textContent).toBe("")
  await turn({ ...asked, answer: "" })
  expect(host.textContent).toContain("How is my goal doing?")
  expect(host.textContent).not.toContain("Friendly Assistant")
  await turn({ ...asked, answer: "It's waiting" })
  await turn({ ...asked, answer: "It's waiting for approval." })
  expect(host.textContent).toContain("It's waiting for approval.")
  await turn(null)
  expect(host.textContent).toBe("")
})

it("isn't shown in a conversation it doesn't belong to", async () => {
  await show(<LiveVoiceTurnRow conversationId="c2" />)
  await turn({ ...asked, answer: "It's waiting." })
  expect(host.textContent).toBe("")
})

it("is shown in a new conversation that has no name yet", async () => {
  await show(<LiveVoiceTurnRow />)
  await turn({ conversationId: null, said: "Good morning", answer: "" })
  expect(host.textContent).toContain("Good morning")
})
