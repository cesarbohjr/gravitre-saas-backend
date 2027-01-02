/**
 * Which configured agent voice speaks the replies. It changes how they sound, not how they are
 * written. Agents without a voice of their own are left out.
 */
import { agentDisplayName } from "@/lib/agents-roster"
import { effectiveVoiceLabel } from "@/lib/effective-voice-label"
import { voiceProfileIsConfigured } from "@/lib/voice-configure-gate"
import type { Agent } from "@/types/api"

export const AI_VOICE_AGENT_DEFAULT = "default"

export function spokenVoiceChoices(agents: Agent[], value: string) {
  const options = [
    { value: AI_VOICE_AGENT_DEFAULT, label: "Default spoken voice", detail: "The workspace’s voice" },
    ...agents
      .filter((agent) => (!agent.status || agent.status === "active") && voiceProfileIsConfigured(agent.voiceProfile))
      .map((agent) => ({
        value: agent.id,
        label: effectiveVoiceLabel(agent.voiceProfile),
        detail: `Use ${agentDisplayName(agent.name)}’s voice${agent.department ? ` · ${agent.department}` : ""}`,
      })),
  ]
  const chosen = options.find((option) => option.value === value) ?? options[0]
  return { options, value: chosen.value, label: chosen.label }
}
