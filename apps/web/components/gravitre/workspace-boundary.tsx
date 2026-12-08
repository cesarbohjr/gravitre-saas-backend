"use client"

import { Fragment, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react"
import { useSWRConfig } from "swr"
import { ENVIRONMENT_STORAGE_KEY, getSelectedEnvironmentFromStorage, invalidateEnvironmentCache } from "@/lib/environment-context"
import { getSelectedOrgFromStorage, invalidateOrgCache, ORG_STORAGE_KEY } from "@/lib/org-context"
import { WORKSPACE_SCOPE_CHANGED } from "@/lib/request-workspace-scope"

/** The selected org and environment as one value; empty until an org is selected. */
export function readActiveWorkspace(): string {
  const orgId = getSelectedOrgFromStorage()?.id
  return orgId ? JSON.stringify([orgId, getSelectedEnvironmentFromStorage()]) : ""
}

function subscribe(onChange: () => void) {
  const fromOtherTab = (event: StorageEvent) => {
    if (event.key !== null && event.key !== ORG_STORAGE_KEY && event.key !== ENVIRONMENT_STORAGE_KEY) return
    // This tab's in-memory copies were written by the old selection: drop them before anything reads them.
    invalidateOrgCache()
    invalidateEnvironmentCache()
    if (event.key === null || event.key === ENVIRONMENT_STORAGE_KEY) {
      window.dispatchEvent(new CustomEvent("gravitre:environment-changed", { detail: getSelectedEnvironmentFromStorage() }))
    }
    onChange()
  }
  window.addEventListener("storage", fromOtherTab)
  window.addEventListener(WORKSPACE_SCOPE_CHANGED, onChange)
  window.addEventListener("gravitre:environment-changed", onChange)
  return () => {
    window.removeEventListener("storage", fromOtherTab)
    window.removeEventListener(WORKSPACE_SCOPE_CHANGED, onChange)
    window.removeEventListener("gravitre:environment-changed", onChange)
  }
}

/**
 * One boundary for customer data. When the selected org or environment changes, in this tab or in
 * another, everything below it is dropped before the next paint: every SWR cache entry is cleared,
 * which also discards the answers of requests still in flight, and the subtree remounts, so no
 * component state, provider state or pending result from the old workspace can render in the new
 * one. Core still decides what each request may see; this only keeps the browser from showing or
 * holding one workspace's data under another.
 */
export function WorkspaceBoundary({ children }: { children: ReactNode }) {
  const workspace = useSyncExternalStore(subscribe, readActiveWorkspace, () => "")
  const { mutate } = useSWRConfig()
  const settled = useRef<string | null>(null)
  const [epoch, setEpoch] = useState(0)

  useLayoutEffect(() => {
    // The first selection (on sign-in or after a cleared selection) has no earlier data to drop.
    if (!workspace) return
    if (settled.current === null || settled.current === workspace) {
      settled.current = workspace
      return
    }
    settled.current = workspace
    // Clear every entry. SWR then discards the answer of any request that started before this.
    void mutate(() => true, undefined, { revalidate: false })
    setEpoch((value) => value + 1)
  }, [workspace, mutate])

  useEffect(() => {
    if (epoch === 0) return
    // The remounted views may have joined a request that started before the switch, whose answer
    // is discarded. Revalidating drops those markers and asks again for the new workspace.
    void mutate(() => true)
  }, [epoch, mutate])

  return <Fragment key={epoch}>{children}</Fragment>
}
