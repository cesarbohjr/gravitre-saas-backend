import { readFileSync } from "node:fs"
import path from "node:path"

import { describe, expect, it } from "vitest"

import { voiceTurnBelongsToActiveConversation } from "@/lib/voice-turn-routing"

describe("voiceTurnBelongsToActiveConversation", () => {
  it("keeps a turn in the conversation it ran in", () => {
    expect(voiceTurnBelongsToActiveConversation("c1", "c1")).toBe(true)
  })
  it("refuses a turn from a conversation the person has left", () => {
    expect(voiceTurnBelongsToActiveConversation("c1", "c2")).toBe(false)
  })
  it("accepts a first turn that creates the conversation", () => {
    expect(voiceTurnBelongsToActiveConversation("c1", null)).toBe(true)
    expect(voiceTurnBelongsToActiveConversation(null, "c1")).toBe(true)
  })
})

/**
 * Static guard on the workspace wiring (the workspace is not rendered here). It fails if the
 * interruption or conversation-switch hooks are removed.
 */
describe("ai-workspace voice interruption wiring (static)", () => {
  const source = readFileSync(path.join(__dirname, "../../app/(app)/ai/_components/ai-workspace.tsx"), "utf8")
  const voiceOptions = source.slice(source.indexOf("useVoiceDuplexSession({"), source.indexOf("onAudioMissing:"))

  it("silences recovery speech when the person interrupts or speaks again", () => {
    expect(voiceOptions).toMatch(/onSpeechInterrupted:\s*\(\)\s*=>\s*\{\s*if \(voiceAudioRecoveryOwnsTurnRef\.current\) stopAgentVoice\(\)/)
    expect(voiceOptions).toMatch(/onSpeechStopped:\s*\(\)\s*=>\s*\{\s*if \(voiceAudioRecoveryOwnsTurnRef\.current\) stopAgentVoice\(\)/)
    expect(voiceOptions).toMatch(/onUserFinal:[\s\S]*if \(voiceAudioRecoveryOwnsTurnRef\.current\) stopAgentVoice\(\)/)
  })

  it("does not write a turn from another conversation into the open thread", () => {
    expect(voiceOptions).toMatch(/onTurnComplete:[\s\S]*voiceTurnBelongsToActiveConversation\(result\.conversationId, activeConversationIdRef\.current\)[\s\S]*return/)
  })

  it("asks Core for the task state after a voice turn", () => {
    expect(voiceOptions).toMatch(/mutateSwrKey\(`ai-conversation-state-\$\{stateConversationId\}`\)/)
  })

  it("ends the live voice session before switching or starting a conversation", () => {
    const leave = source.slice(source.indexOf("const leaveConversation = useCallback("), source.indexOf("// Only a turn that is actually running"))
    const select = source.slice(source.indexOf("const handleSelectConversation = useCallback("), source.indexOf("messagesLoadGenerationRef.current += 1", source.indexOf("const handleSelectConversation")))
    const fresh = source.slice(source.indexOf("const handleNewConversation = useCallback("), source.indexOf("messagesLoadGenerationRef.current += 1", source.indexOf("const handleNewConversation")))
    expect(leave).toContain("stopVoiceForSwitchRef.current?.()")
    expect(select).toContain("leaveConversation()")
    expect(fresh).toContain("leaveConversation()")
    expect(source).toMatch(/stopVoiceForSwitchRef\.current = \(\) => \{[\s\S]*stopAgentVoice\(\)[\s\S]*if \(duplexIsActive\) stopDuplex\(\)/)
  })

  it("routes approve answers and failures through Core's outcome", () => {
    const approve = source.slice(source.indexOf("const handleConfirmExecution"), source.indexOf("const notifyInlineTaskComplete"))
    expect(approve).toContain("describeApproveAnswer(result)")
    expect(approve).toContain("describeApproveFailure(error")
    expect(approve).toContain("outcome.confirmedComplete && notifications")
    expect(approve).not.toMatch(/"Done\."/)
  })
})
