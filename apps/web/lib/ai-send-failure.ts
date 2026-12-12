import { useSyncExternalStore } from "react"
import { parseChatError } from "@/lib/chat-errors"

/**
 * Why the last chat send didn't get an answer, for the runtime status line and its Details panel.
 * A toast fades; this stays until the next send. `answered` means Gravitre replied with an error
 * (a refusal or "unavailable") before any reply streamed, so the message was not acted on. Otherwise
 * the connection ended without a reliable answer and a reply may have been saved.
 */
export type AiSendFailure = { reason: string; answered: boolean }

let current: AiSendFailure | null = null
const listeners = new Set<() => void>()

export function setAiSendFailure(next: AiSendFailure | null): void {
  if (next === current || (next && current && next.reason === current.reason && next.answered === current.answered)) return
  current = next
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useAiSendFailure(): AiSendFailure | null {
  return useSyncExternalStore(subscribe, () => current, () => null)
}

/** Whether the error carries Gravitre's own JSON error answer (`detail` or `error`). */
function hasErrorAnswer(raw: string): boolean {
  try {
    const parsed = JSON.parse(raw) as { detail?: unknown; error?: unknown }
    return (typeof parsed.detail === "string" && parsed.detail.length > 0) || (typeof parsed.error === "string" && parsed.error.length > 0)
  } catch {
    return false
  }
}

export function aiSendFailureFrom(error: Error): AiSendFailure {
  return { reason: parseChatError(error), answered: hasErrorAnswer(error.message?.trim() ?? "") }
}
