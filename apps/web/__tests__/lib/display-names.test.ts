import { describe, expect, it } from "vitest"
import { looksLikeCode, personName, plainLabel } from "@/lib/display-names"

const ID = "7b063d0d-6bb6-4591-b379-76ebe93a2b51"

describe("names people see", () => {
  it.each([
    ["Maya Torres", null, "Maya Torres"],
    [null, "maya.torres@example.com", "Maya Torres"],
    ["maya.torres@example.com", null, "Maya Torres"],
    [ID, null, "A teammate"],
    [ID, "maya@example.com", "Maya"],
    [null, "user-a4d2a45a0a144b5186b0074508378bd4@example.test", "A teammate"],
    [null, null, "A teammate"],
  ])("%s / %s", (name, email, shown) => expect(personName(name, email)).toBe(shown))
  it.each([
    ["awaiting_approval", "Awaiting approval"], ["sla_rescue", "SLA rescue"], ["freshservice.tickets.get", "Freshservice tickets get"],
    ["FAILED", "Failed"], ["Already words here", "Already words here"], [ID, ""], [null, ""],
  ])("%s", (key, shown) => expect(plainLabel(key)).toBe(shown))
  it("knows a code from a word", () => {
    for (const code of [ID, "module_a_terminal_status", "freshservice.tickets.get"]) expect(looksLikeCode(code)).toBe(true)
    for (const word of ["Maya", "SLA Rescue", "Resolved", "effectiveness", "gravitre.app and more"]) expect(looksLikeCode(word)).toBe(false)
  })
})
