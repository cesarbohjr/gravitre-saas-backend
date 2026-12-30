import { describe, expect, it } from "vitest"
import { voiceActivityLabel } from "@/lib/chat-agent-status"
import { resolveVoiceOrbCopy } from "@/components/gravitre/assistant/voice-presentation"

// Audit: the voice orb showed a leftover text-turn label ("Done…", "Running the requested action…")
// while Voice was speaking, because text-chat flags are false during a duplex turn.
describe("voice orb label ignores stale text-turn labels", () => {
  it.each(["Done…", "Done.", "Completed", "Task completed…", "Running the requested action…", "Waiting for your approval…"])("drops %s", (label) => {
    expect(voiceActivityLabel(label)).toBeNull()
    const copy = resolveVoiceOrbCopy({ speaker: "agent", agentLabel: "Gravitre", activityLabel: label, presence: "speaking" })
    expect(copy.label).not.toBe(label)
  })

  it("keeps a live label", () => {
    expect(voiceActivityLabel("Preparing something for your approval…")).toBe("Preparing something for your approval…")
    expect(voiceActivityLabel("  ")).toBeNull()
    expect(voiceActivityLabel(null)).toBeNull()
  })
})
