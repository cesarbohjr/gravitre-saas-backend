"use client"

import { plainLabel } from "@/lib/display-names"
import { useState } from "react"
import Link from "next/link"
import useSWR from "swr"
import { toast } from "@/components/intelligence/overlays/toast"
import { intelligenceApi, mlAdminApi, type ModelCapabilityInventory } from "@/lib/api"
import { useOrgAdmin } from "@/lib/use-org-admin"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"

export function LearningCapabilitiesPanel({ enabled, technicalInventory = false }: {
  enabled: boolean; technicalInventory?: boolean
}) {
  const { isAdmin } = useOrgAdmin()
  const [expanded, setExpanded] = useState(technicalInventory)
  const adminInventory = technicalInventory && isAdmin
  const { data, error, isLoading, mutate } = useSWR(
    enabled && (technicalInventory ? isAdmin : expanded)
      ? (adminInventory ? "admin/ml/models" : "intelligence/models/catalog") : null,
    () => adminInventory ? mlAdminApi.listCatalog() : intelligenceApi.modelCatalog(),
    { revalidateOnFocus: false },
  )
  const [pending, setPending] = useState<string | null>(null)
  const capabilities = data?.learningCapabilities ?? []
  const advanced = adminInventory
    ? Object.values(data?.inventory ?? {}).filter((row) => row.visibility === "admin_technical") : []

  async function train(model: ModelCapabilityInventory) {
    if (!isAdmin || !model.manual_training_supported || pending) return
    setPending(model.id)
    try {
      const result = await mlAdminApi.trainModel(model.id)
      toast.message(result.temporal ? "Training queued" : result.trained ? "Training finished. It isn’t in use until it passes its checks." : "No new model was made", {
        description: result.reason ? plainLabel(result.reason) : undefined,
      })
      await mutate()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not request training")
    } finally { setPending(null) }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>What Gravitre can learn</CardTitle>
        <CardDescription>
          Learning is {data?.learningActivity?.enabled === true ? "on. Improvement hasn’t been verified yet" : data?.learningActivity?.enabled === false ? "off" : "not checked yet"}.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {error ? <p role="alert">Could not load what Gravitre can learn.</p> : isLoading ? <p>Loading…</p> : (
          <details open={expanded} onToggle={(event) => setExpanded(event.currentTarget.open)}>
            <summary className="cursor-pointer font-medium">See each one and the data it needs{data ? ` (${capabilities.length})` : ""}</summary>
            <div className="mt-3 space-y-3">
              {capabilities.map((model) => (
                <div key={model.id} className="rounded-lg border p-4 space-y-2">
                  <Link className="font-medium underline" href={`/intelligence/models/${encodeURIComponent(model.id)}`}>{model.label}</Link>
                  <p className="text-sm text-muted-foreground">{model.capabilities.map((name) => plainLabel(name)).join(", ") || "Supports other models"}</p>
                  <p className="text-sm">Needs: {model.data_requirement || "not available"}.</p>
                  <p className="text-sm">Your data: {plainLabel(model.data_eligibility.status === "not_verified" ? "not checked yet" : model.data_eligibility.status).toLowerCase()}. {model.data_eligibility.note}</p>
                  <p className="text-sm">Collected so far: {Object.entries(model.data_eligibility.observed_counts).map(([key, count]) => `${count} ${plainLabel(key).toLowerCase()}`).join("; ") || "not available"}</p>
                  <p className="text-sm">Verified results: {model.verified_outcomes_count ?? "not checked yet"}.</p>
                  {isAdmin && model.manual_training_supported ? (
                    <Button size="sm" variant="outline" disabled={pending !== null} onClick={() => void train(model)}>
                      {pending === model.id ? "Submitting…" : "Request training"}
                    </Button>
                  ) : model.training_unavailable_reason ? <p className="text-sm text-muted-foreground">You can’t train this one: {plainLabel(model.training_unavailable_reason).toLowerCase()}.</p> : null}
                </div>
              ))}
              {!capabilities.length ? <p>Nothing to show yet.</p> : null}
            </div>
          </details>
        )}
        {adminInventory && advanced.length > 0 ? (
          <details>
            <summary className="cursor-pointer font-medium">Not available to customers ({advanced.length})</summary>
            <p className="mt-2 text-sm text-muted-foreground">Planned or turned off. These can’t be trained.</p>
            <ul className="mt-3 space-y-2">{advanced.map((model) => (
              <li key={model.id} className="rounded border p-3 text-sm">
                <strong>{model.label}</strong> · {plainLabel(String(data?.catalog[model.id]?.status ?? ""), "Status not available")}
                <p>{model.data_requirement || "What it needs isn’t available"}</p>
                <p>Uses instead: {plainLabel(model.fallback, "not available")}. Working check: {model.inference_health === "not_verified" ? "not checked yet" : plainLabel(model.inference_health).toLowerCase()}.</p>
              </li>
            ))}</ul>
          </details>
        ) : null}
      </CardContent>
    </Card>
  )
}
