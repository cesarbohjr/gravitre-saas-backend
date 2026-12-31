import { describe, expect, it } from "vitest"
import { permissionPhrase, agentDisplayName, withDisplayNames } from "@/lib/agents-roster"
import { plainMemory, plainMemorySource, withoutCodes } from "@/lib/intelligence/plain-memory"

const id = "326ab8c2-2aa0-5e85-905b-9c45209a35ab"

describe("stored codes never reach the page", () => {
  it("names the thing instead of its id", () => {
    expect(withoutCodes(`Workflow ${id} has failed 3 times.`)).toBe("A workflow has failed 3 times.")
    expect(withoutCodes(`Recorded for Recommendation ${id}.`)).toBe("Recorded for a recommendation.")
    expect(withoutCodes(`Improved objective:tickets_resolved`)).toBe("Improved objective tickets resolved")
    expect(withoutCodes("Call Ana at 10:30 about renewal")).toBe("Call Ana at 10:30 about renewal")
  })
  it("reads a stored result as a sentence and keeps a failure a failure", () => {
    expect(plainMemory("Outcome (workflow_executed); action=execute_task; status=completed")).toBe("A task completed.")
    expect(plainMemory("Outcome (workflow_failed); action=execute_task; status=error; error=Could not connect")).toBe("A task failed: Could not connect")
    expect(plainMemory("Outcome (workflow_executed); action=execute_task; status=awaiting_approval")).toBe("A task: awaiting approval.")
    expect(plainMemory("Prefers short emails")).toBe("Prefers short emails")
    expect(plainMemorySource("learn_outcome:workflow_failed")).toBe("Its own past work")
    expect(plainMemorySource(id)).toBeNull()
  })
  it("reads permissions and names as words", () => {
    expect(permissionPhrase("hubspot.contacts.create")).toBe("Create contacts in HubSpot")
    expect(permissionPhrase("hubspot.contacts.*")).toBe("Anything with contacts in HubSpot")
    expect(permissionPhrase("hubspot.*")).toBe("Everything in HubSpot")
    expect(permissionPhrase("contacts.read")).toBe("Read contacts")
    expect(permissionPhrase("Create CRM record")).toBe("Create CRM record")
    expect(agentDisplayName("Msp Service Coordinator")).toBe("MSP Service Coordinator")
    expect(withDisplayNames([{ id: "a", name: "Msp Service Coordinator" }])).toEqual([{ id: "a", name: "MSP Service Coordinator" }])
    expect(withDisplayNames(undefined)).toEqual([])
  })
})
