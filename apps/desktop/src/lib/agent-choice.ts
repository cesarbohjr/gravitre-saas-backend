/**
 * The agent chosen for Ask and Voice, kept per workspace and environment on this computer.
 * A choice made in one workspace is never used in another: each scope has its own entry, and a
 * stored id is used only while it is one of that workspace's agents once Core has listed them.
 */
const PREFIX = "gravitre.desktop.agent:"

export const agentChoiceKey = (orgId: string, environment: string) => `${PREFIX}${orgId}:${environment || "production"}`

export function readAgentChoice(key: string): string {
  try {
    return localStorage.getItem(key) || ""
  } catch {
    return ""
  }
}

export function saveAgentChoice(key: string, agentId: string) {
  try {
    if (agentId) localStorage.setItem(key, agentId)
    else localStorage.removeItem(key)
  } catch {
    /* storage unavailable: the choice lasts for this window only */
  }
}

/**
 * The id to send. Before Core has listed this workspace's agents, the workspace's own stored
 * choice stands; once listed, a choice that is not among them falls back to the default agent.
 */
export function effectiveAgentChoice(stored: string, agents: { id: string }[] | null): string {
  if (!stored) return ""
  if (agents === null) return stored
  return agents.some((a) => a.id === stored) ? stored : ""
}

/** Forget every workspace's choice. Used at sign-out. */
export function clearAllAgentChoices() {
  try {
    const keys: string[] = []
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i)
      if (key && key.startsWith(PREFIX)) keys.push(key)
    }
    for (const key of keys) localStorage.removeItem(key)
  } catch {
    /* nothing kept */
  }
}
