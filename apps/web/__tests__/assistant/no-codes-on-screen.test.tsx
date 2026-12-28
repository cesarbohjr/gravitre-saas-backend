import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { CanonicalArtifactTable } from "@/components/gravitre/assistant/chat-execution-panel"
import { PreActionCard } from "@/components/gravitre/pre-action-card"

const visible = (html: string) => html.replace(/<span hidden[^>]*>.*?<\/span>/g, "").replace(/<[^>]+>/g, " ")

describe("the assistant never prints codes", () => {
  it("names the action instead of showing its stored key", () => {
    const text = visible(renderToStaticMarkup(
      <PreActionCard variant="chat" payload={{ id: "p", title: "Restore access", action: "salesforce.permission_set.update", requiresApproval: true, source: "pending_task" } as never} />,
    ))
    expect(text).toContain("Needs your approval")
    expect(text).not.toMatch(/permission_set|salesforce\./)
  })

  it("keeps plan, observation, screenshot and path codes behind the support reference", () => {
    const plan = "0b1f7a52-6f0e-4c1c-9d3e-2f7a1b3c4d5e"
    const text = visible(renderToStaticMarkup(
      <CanonicalArtifactTable rows={[{ field: "Page" }]} planId={plan} observationIds={["obs_1234"]} executionPath="computer_browser_read" screenshotDigest="abcdef0123456789abcdef" />,
    ))
    expect(text).toContain("Copy support reference")
    expect(text).not.toMatch(/0b1f7a52|obs_1234|computer_browser_read|abcdef01/)
  })
})
