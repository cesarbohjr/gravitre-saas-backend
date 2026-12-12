"use client"

import useSWR from "swr"
import { mesonApi, type MesonNodeReliabilityResponse } from "@/lib/api"
import { tierAtLeast, useEntitlements } from "@/lib/entitlements-context"

/**
 * Meson node reliability is a Control-tier read (backend `meson.py`, `require_tier("control")`). A workspace
 * below that tier gets a 403 "Upgrade required", so the builder doesn't ask for it: no request, no panel
 * data, no console error. While entitlements are loading nothing is requested. Any other failure from an
 * eligible workspace still surfaces as before.
 */
export function useNodeReliability(workflowId: string, canPersist: boolean) {
  const { tier, loading } = useEntitlements()
  const eligible = !loading && tierAtLeast(tier, "control")
  return useSWR<MesonNodeReliabilityResponse>(
    canPersist && eligible ? `meson-node-reliability-${workflowId}` : null,
    () => mesonApi.nodeReliability(workflowId),
    { revalidateOnFocus: false },
  )
}
