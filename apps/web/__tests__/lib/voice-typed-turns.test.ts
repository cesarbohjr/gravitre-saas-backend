import { describe, expect, it } from "vitest"

import { chatOnlyChoice, pairAnswer } from "@/lib/voice-live-turn"

describe("which question an answer belongs to", () => {
  const turn = { asked: "", last: "What is waiting?", streamed: "One run.", full: "One run.", shown: false }

  it("is the one asked last, and is shown once", () => {
    expect(pairAnswer(turn)).toEqual({ earlier: false, said: "What is waiting?", answer: "One run." })
    expect(pairAnswer({ ...turn, asked: "what is  waiting?" })?.earlier).toBe(false)
    expect(pairAnswer({ ...turn, shown: true })).toBeNull()
  })

  it("is the earlier one when another arrived meanwhile, with that answer's own words; the second is still shown after it", () => {
    const meanwhile = { ...turn, asked: "How is my goal?", full: "It's waiting for approval.", streamed: "for approval." }
    expect(pairAnswer(meanwhile)).toEqual({ earlier: true, said: "How is my goal?", answer: "It's waiting for approval." })
    expect(pairAnswer({ ...turn, asked: "What is waiting?" })).toEqual({ earlier: false, said: "What is waiting?", answer: "One run." })
  })

  it("keeps the whole request when it was said in two parts", () => {
    expect(pairAnswer({ ...turn, asked: "Email Sarah the deck and cc Mike", last: "and cc Mike" })).toMatchObject({ earlier: false, said: "Email Sarah the deck and cc Mike" })
  })
})

describe("typing while Voice is open", () => {
  const plain = { mode: "fast", department: "all", responseStyle: "friendly", defaultStyle: "friendly", selected: undefined, scopedAgent: false }

  it("goes to Voice when nothing was chosen that Voice doesn't know about", () => {
    expect(chatOnlyChoice(plain)).toBe(false)
    expect(chatOnlyChoice({ ...plain, scopedAgent: true, mode: "deep", responseStyle: "direct" })).toBe(false)
  })

  it.each([{ mode: "deep" }, { department: "sales" }, { responseStyle: "direct" }, { selected: { id: "run-1" } }, { scopedAgent: true, department: "sales" }])(
    "goes to Chat, which honours it, with %o", (chosen) => expect(chatOnlyChoice({ ...plain, ...chosen })).toBe(true))
})
