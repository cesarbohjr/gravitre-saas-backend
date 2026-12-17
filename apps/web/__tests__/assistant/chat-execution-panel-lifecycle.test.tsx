import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { ChatExecutionPanel, type ChatExecutionResult } from "@/components/gravitre/assistant/chat-execution-panel"

// F-01 in the execution card: the "Task completed" card needs the same proof as the status pill.
const write = (extra: Partial<ChatExecutionResult>): ChatExecutionResult => ({
  success: true,
  title: "Email sent",
  body: "Sent the follow-up to Dana.",
  ...extra,
})
const html = (result: ChatExecutionResult) => renderToStaticMarkup(<ChatExecutionPanel dialogueMode="answer" executionResult={result} />)
const env = (customer_stage: string, semantic_stage: string, execution_verified = false) => ({
  lifecycle_envelope: { customer_stage, semantic_stage, execution_verified, pending_invoke_action: "gmail.send" },
})

describe("ChatExecutionPanel follows Core's lifecycle, not success alone", () => {
  it.each([
    ["accepted", "APPROVED", "Ready to execute"],
    ["accepted", "AWAITING_APPROVAL", "Awaiting approval"],
    ["failed", "FAILED", "Action failed"],
    ["cancelled", "CANCELLED", "Action cancelled"],
    ["verified", "VERIFIED", "Checking the result"],
  ])("%s / %s with success:true shows %s, not the success card", (customer, semantic, label) => {
    const out = html(write(env(customer, semantic)))
    expect(out).toContain(label)
    expect(out).not.toContain("Task completed")
    expect(out).not.toContain("Sent the follow-up to Dana.")
  })

  it("a governed write with no envelope and no verification is still being checked", () => {
    const out = html(write({ governed_write: true }))
    expect(out).toContain("Checking result")
    expect(out).not.toContain("Task completed")
  })

  it("does not let an accepted lifecycle mask explicit uncertainty", () => {
    const out = html(write({ ...env("accepted", "APPROVED"), error_code: "outcome_uncertain" }))
    expect(out).toContain("Outcome unconfirmed")
    expect(out).not.toContain("Ready to execute")
    expect(out).not.toContain("Task completed")
  })

  it("does not display verified when explicit governed evidence contradicts it", () => {
    const out = html(write({ ...env("verified", "VERIFIED", true), governed_write: true, outcome_verified: false }))
    expect(out).toContain("Checking result")
    expect(out).not.toContain("Result verified")
    expect(out).not.toContain("Task completed")
  })

  it("a verified write still gets its result card", () => {
    const out = html(write(env("verified", "VERIFIED", true)))
    expect(out).toContain("Sent the follow-up to Dana.")
  })

  it("a read-only result with no envelope keeps its result card", () => {
    expect(html(write({}))).toContain("Sent the follow-up to Dana.")
  })

  it("a failure with no envelope keeps the detailed failure card", () => {
    const out = html({ success: false, title: "Couldn't send", body: "Gmail refused the request." })
    expect(out).toContain("Gmail refused the request.")
  })
})
