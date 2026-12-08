"use client"

import { useCallback, useRef, useState } from "react"
import { classifyWriteFailure } from "@/lib/write-outcome"

/**
 * One rule for every place a person decides an approval (the Approvals page, the Trust & Safety
 * queue and the run page): a decision that got no answer from Core (timeout, lost connection, a
 * 5xx, an answer withheld after a workspace switch) may or may not have gone through. It is never
 * retried, and no second decision is offered on that request until the person reloads and sees
 * what Core recorded. A refusal Core did answer is not unconfirmed.
 */
export const UNCONFIRMED_DECISION_NOTICE =
  "Gravitre didn't get an answer about your decision, so it may or may not have gone through. Reload to see what was recorded before deciding again."

export function isUnconfirmedDecision(error: unknown): boolean {
  return classifyWriteFailure(error).kind === "uncertain"
}

export function useUnconfirmedDecisions() {
  const [ids, setIds] = useState<ReadonlySet<string>>(() => new Set())
  // Also kept in a ref: a toast action or shortcut created in an earlier render must still see it.
  const live = useRef<Set<string>>(new Set())
  /** Records the request as unconfirmed when the failure is uncertain. True when it did. */
  const hold = useCallback((id: string, error: unknown): boolean => {
    if (!isUnconfirmedDecision(error)) return false
    live.current.add(id)
    setIds((prev) => (prev.has(id) ? prev : new Set(prev).add(id)))
    return true
  }, [])
  // `ids` in the deps re-renders consumers; the ref answers for closures from older renders.
  const has = useCallback((id: string | null | undefined) => (id ? live.current.has(id) : false), [ids]) // eslint-disable-line react-hooks/exhaustive-deps
  return { has, hold }
}
