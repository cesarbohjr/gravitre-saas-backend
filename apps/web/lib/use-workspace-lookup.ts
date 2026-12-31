"use client"

import { useCallback, useEffect, useState } from "react"
import { ensureSelectedOrg, getQuickOrgId } from "@/lib/org-context"

/**
 * The selected workspace: `undefined` while it's being looked up, `null` when none was found (this person belongs to
 * none, or it couldn't be checked). The two need different words: one is loading, the other never ends by itself.
 */
export function useWorkspaceLookup(userId: string | null | undefined) {
  const [orgId, setOrgId] = useState<string | null | undefined>(() => getQuickOrgId() ?? undefined)
  const [tries, setTries] = useState(0)
  useEffect(() => {
    if (!userId) return
    let current = true
    // A lookup that found none is remembered, so trying again has to ask afresh.
    void ensureSelectedOrg(tries > 0).then((found) => { if (current) setOrgId(found) })
    return () => { current = false }
  }, [userId, tries])
  const retry = useCallback(() => {
    setOrgId(undefined)
    setTries((n) => n + 1)
  }, [])
  return { orgId, retry }
}
