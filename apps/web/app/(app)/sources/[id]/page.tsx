"use client"

import { plainLabel } from "@/lib/display-names"
import { useMemo, useRef, useState } from "react"
import useSWR, { useSWRConfig } from "swr"
import { useRouter, useParams } from "next/navigation"
import Link from "next/link"
import { AppShell } from "@/components/gravitre/app-shell"
import { AdaptiveDataView } from "@/components/gravitre/adaptive-data-view"
import { ConnectorIcon } from "@/components/gravitre/connector-icon"
import { HeroPill, PageHero } from "@/components/gravitre/page-hero"
import { BandPanel } from "@/components/workspace/band-panel"
import { SourcesArt } from "@/components/agents/art/agents-art"
import { sourceTypeVendorKey } from "@/lib/brand-vendor"
import { EnvironmentBadge } from "@/components/gravitre/environment-badge"
import { SourceQueryPanel } from "@/components/gravitre/source-query-panel"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { ApiError, fetcher as apiFetcher } from "@/lib/fetcher"
import { usePublishGravitreAISelection } from "@/components/gravitre/ai-workspace-provider"
import { AskGravitreSummonButton } from "@/components/intelligence/ask-gravitre-summon-button"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Illustration } from "@/components/gravitre/illustration"
import { formatReportedCount as formatCount, reportedNumber, sourceSyncFeedback } from "@/lib/source-evidence"
import { sourcesApi } from "@/lib/api"
import { buildWorkflowFromSourceUrl } from "@/lib/source-workflow-handoff"
import { useAuth } from "@/lib/auth-context"
import { toast } from "@/components/agents/overlays/toast"
import {
  ArrowLeft,
  RefreshCw,
  Trash2,
  Activity,
  Check,
  AlertCircle,
  ExternalLink,
  Loader2,
} from "lucide-react"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog"

function formatRelative(iso: string | undefined): string {
  if (!iso) return "Not reported"
  const timestamp = new Date(iso)
  if (Number.isNaN(timestamp.getTime())) return "Not reported"
  const diffMs = Date.now() - timestamp.getTime()
  const minutes = Math.max(0, Math.floor(diffMs / 60000))
  if (minutes < 1) return "Just now"
  const ago = (count: number, unit: string) => `${count} ${unit}${count === 1 ? "" : "s"} ago`
  if (minutes < 60) return ago(minutes, "minute")
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return ago(hours, "hour")
  return ago(Math.floor(hours / 24), "day")
}

/** How a sync started, in plain words. Blank reads as not reported, never as a person. */
function syncStartedBy(trigger: unknown): string {
  const value = typeof trigger === "string" ? trigger.trim().toLowerCase() : ""
  if (!value) return "Start not reported"
  if (/schedul|interval|auto/.test(value)) return "Started on a schedule"
  if (/manual|user/.test(value)) return "Started by a person"
  return plainLabel(value)
}

interface SchemaTable {
  name: string
  schema?: string
  columns?: Array<{ name: string; type: string }>
}

export default function SourceDetailPage() {
  const router = useRouter()
  const { mutate: mutateCache } = useSWRConfig()
  const params = useParams()
  const sourceId = String(params.id ?? "")
  const { user } = useAuth()
  const [deleteModalOpen, setDeleteModalOpen] = useState(false)
  const [testingConnection, setTestingConnection] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const mutationLock = useRef(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [testSucceeded, setTestSucceeded] = useState(false)
  const [testUnproven, setTestUnproven] = useState(false)
  const [testMessage, setTestMessage] = useState<string | null>(null)

  const { data, error, isLoading, mutate } = useSWR(
    user && sourceId ? `/api/sources/${sourceId}` : null,
    apiFetcher,
    { revalidateOnFocus: false }
  )
  const { data: schemaData, error: schemaError, isLoading: schemaLoading, mutate: mutateSchema } = useSWR(
    user && sourceId ? `/api/sources/${sourceId}/schema` : null,
    apiFetcher,
    { revalidateOnFocus: false }
  )
  const { data: historyData, error: historyError, isLoading: historyLoading, mutate: mutateHistory } = useSWR(
    user && sourceId ? `/api/sources/${sourceId}/sync-history` : null,
    apiFetcher,
    { revalidateOnFocus: false }
  )

  const source = (data as { source?: Record<string, unknown> } | undefined)?.source
  usePublishGravitreAISelection(source ? { kind: "source", id: sourceId, label: String(source.name ?? "Source") } : null)
  const schemaTables = useMemo(() => {
    const tables = (schemaData as { tables?: SchemaTable[] } | undefined)?.tables
    return Array.isArray(tables) ? tables : []
  }, [schemaData])
  const history = (historyData as { history?: Array<Record<string, unknown>> } | undefined)?.history ?? []

  const suggestions = useMemo(
    () =>
      schemaTables.slice(0, 3).flatMap((table) => [
        `How many rows are in ${table.name}?`,
        `Show 10 sample rows from ${table.name}`,
      ]),
    [schemaTables]
  )

  const handleSync = async () => {
    if (mutationLock.current) return
    mutationLock.current = true
    try {
      setSyncing(true)
      const feedback = sourceSyncFeedback(await sourcesApi.sync(sourceId))
      if (feedback.kind === "error") toast.error(feedback.message)
      else if (feedback.kind === "success") toast.success(feedback.message)
      else toast.message(feedback.message)
      await Promise.allSettled([mutate(), mutateHistory(), mutateSchema()])
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Sync failed")
    } finally {
      mutationLock.current = false
      setSyncing(false)
    }
  }

  const handleTestConnection = async () => {
    if (mutationLock.current) return
    mutationLock.current = true
    try {
      setTestingConnection(true)
      setTestMessage(null)
      setTestSucceeded(false)
      setTestUnproven(false)
      const result = await sourcesApi.testExisting(sourceId)
      setTestSucceeded(result.success === true && result.signInChecked !== false)
      setTestUnproven(result.success === true && result.signInChecked === false)
      setTestMessage(result.message ?? (result.success ? "Connection successful" : "Connection failed"))
      if (!result.success) toast.error(result.message ?? "Connection test failed")
    } catch (err) {
      setTestMessage(err instanceof Error ? err.message : "Connection test failed")
      toast.error("Connection test failed")
    } finally {
      mutationLock.current = false
      setTestingConnection(false)
    }
  }

  const handleDelete = async () => {
    if (mutationLock.current) return
    mutationLock.current = true
    setDeleting(true)
    setDeleteError(null)
    try {
      await sourcesApi.delete(sourceId)
      // Source deletion invalidates retrieval server-side; revalidate cached source
      // and intelligence views before showing them elsewhere in this session.
      await mutateCache((key) => typeof key === "string" && (
        key.startsWith("/api/sources") || key.startsWith("/api/intelligence") ||
        key.startsWith("intelligence/")
      ))
      toast.success("Source removed. Agents can no longer read it.")
      router.push("/sources")
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : "Delete failed")
    } finally {
      mutationLock.current = false
      setDeleting(false)
    }
  }

  if (isLoading) {
    return (
      <AppShell title="Source">
        <div className="flex h-64 items-center justify-center">
          <Loader2 className="h-8 w-8 animate-spin text-primary" />
        </div>
      </AppShell>
    )
  }

  if (!source) {
    return (
      <AppShell title="Source">
        <div className="p-6">
          <button onClick={() => router.push("/sources")} className="mb-4 flex min-h-11 items-center gap-2 text-sm text-muted-foreground hover:text-foreground">
            <ArrowLeft className="h-4 w-4" /> Back to sources
          </button>
          <Illustration name="moment-error" width={160} className="mb-3" />
          <WorkSectionErrorCard title="Source unavailable" message={error instanceof Error ? error.message : "This source was not returned."} onRetry={() => void mutate()} />
        </div>
      </AppShell>
    )
  }

  const name = String(source.name ?? "Source")
  const status = String(source.status ?? "Not reported")
  const environment = source.environment === "staging" || source.environment === "production" ? source.environment : null
  const busy = syncing || testingConnection || deleting
  const records = source.recordCount ?? source.record_count
  const lastSync = (source.lastSync ?? source.last_sync ?? source.lastSyncAt) as string | undefined
  const tables = schemaData && Array.isArray((schemaData as { tables?: unknown }).tables) ? schemaTables.length : source.tables ?? source.tablesCount

  return (
    <AppShell title={name}>
      <div data-composition="manage" className="mx-auto max-w-6xl">
        <div className="space-y-5 px-[var(--np-page-pad-sm)] pb-8 pt-5 sm:px-[var(--np-page-pad)]">
          <PageHero
            art={<SourcesArt broken={status === "error" ? 1 : 0} />}
            eyebrow="Source"
            back={{ href: "/sources", label: "Sources" }}
            title={name}
            pills={
              <>
                <HeroPill tone={status === "connected" ? (source.signInChecked === false ? "amber" : "green") : status === "error" ? "red" : undefined}>
                  {source.canConnect === false ? "Can't connect yet" : status === "connected" && source.signInChecked === false ? "Sign-in not checked" : plainLabel(status)}
                </HeroPill>
                {environment ? <EnvironmentBadge environment={environment} /> : null}
                {source.type ? (
                  <span className="inline-flex items-center gap-1.5 text-[13px] text-muted-foreground">
                    <ConnectorIcon vendor={sourceTypeVendorKey(String(source.type))} name={name} size="sm" showStatusIndicator={false} />
                    {plainLabel(String(source.type))}
                  </span>
                ) : null}
              </>
            }
            description={String(source.description ?? "Data your agents can read.")}
            stats={[
              { label: "Tables", value: reportedNumber(tables) === null ? (schemaLoading ? null : undefined) : formatCount(tables) },
              { label: "Records", value: reportedNumber(records) === null ? undefined : formatCount(records) },
              { label: "Last sync", value: lastSync ? formatRelative(lastSync) : undefined },
            ]}
            buttons={
              <>
                <Button onClick={() => void handleSync()} disabled={busy}>
                  {syncing ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : <RefreshCw className="h-4 w-4" aria-hidden />}
                  Sync now
                </Button>
                <Button variant="outline" onClick={() => void handleTestConnection()} disabled={busy}>
                  {testingConnection ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : <Activity className="h-4 w-4" aria-hidden />}
                  Test connection
                </Button>
                <AskGravitreSummonButton className="px-2 text-sm" label="Explain this source" prompt="Explain what this source contains, how fresh it is and what uses it." />
              </>
            }
          />
          {error ? <WorkSectionErrorCard title="Couldn't refresh this source" message="You're seeing the last loaded details." onRetry={() => void mutate()} /> : null}

          {testMessage ? (
            <div role="status" className={cn("border-l-2 p-3 text-sm", testSucceeded ? "border-[color:var(--g-brand)] text-[color:var(--g-brand-active)]" : testUnproven ? "border-warning text-foreground" : "border-destructive text-destructive")}>
              {testMessage}
            </div>
          ) : null}

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
          <div className="min-w-0 space-y-5 lg:col-span-2">
            <BandPanel title="Overview">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <p className="text-xs text-muted-foreground font-medium">Connection</p>
                  <p className="mt-1 break-words text-sm text-foreground [overflow-wrap:anywhere]">
                    {source.connectionHost
                      ? `${String(source.connectionHost)}:${String(source.connectionPort ?? "")}`
                      : source.connectorId
                      ? "Through a connected app"
                      : "Not reported"}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground font-medium">Database</p>
                  <p className="mt-1 break-words text-sm text-foreground [overflow-wrap:anywhere]">
                    {String(source.connectionDatabase ?? "Not reported")}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground font-medium">Sync frequency</p>
                  <p className="text-sm text-foreground mt-1">
                    {reportedNumber(source.syncIntervalSeconds) == null ? "Not reported" : `Every ${Math.round(Number(source.syncIntervalSeconds) / 60)} minutes`}
                  </p>
                </div>
              </div>
            </BandPanel>

            <SourceQueryPanel sourceId={sourceId} suggestions={suggestions} />

            <BandPanel title="Tables" note={schemaTables.length > 20 ? `First 20 of ${formatCount(schemaTables.length)}` : undefined}>
              {schemaError ? <WorkSectionErrorCard title="Couldn't load the tables" message={schemaError instanceof ApiError && schemaError.status === 400 ? schemaError.message : undefined} onRetry={() => void mutateSchema()} /> : null}
              <AdaptiveDataView className="border-0">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-border">
                      <th className="text-left py-2 px-3 text-muted-foreground font-medium">Table</th>
                      <th className="text-left py-2 px-3 text-muted-foreground font-medium">Schema</th>
                      <th className="text-left py-2 px-3 text-muted-foreground font-medium">Columns</th>
                    </tr>
                  </thead>
                  <tbody>
                    {schemaTables.length === 0 ? (
                      <tr>
                        <td colSpan={3} className="px-3 py-6 text-center text-muted-foreground">
                          {schemaLoading ? "Loading tables…" : !Array.isArray((schemaData as { tables?: unknown } | undefined)?.tables) ? "Tables not reported" : "No tables found"}
                        </td>
                      </tr>
                    ) : (
                      schemaTables.slice(0, 20).map((table) => (
                        <tr key={`${table.schema ?? "public"}.${table.name}`} className="border-b border-border/50">
                          <td className="py-2 px-3 font-mono text-foreground">{table.name}</td>
                          <td className="py-2 px-3 text-muted-foreground">{table.schema ?? "Not reported"}</td>
                          <td className="py-2 px-3 text-muted-foreground">{table.columns?.length ?? "Not reported"}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </AdaptiveDataView>
            </BandPanel>

            <BandPanel title="Sync history">
              <div className="space-y-2">
                {historyError ? <WorkSectionErrorCard title="Could not refresh sync history" onRetry={() => void mutateHistory()} /> : null}
                {history.length === 0 ? (
                  <div>
                  {!historyLoading ? <Illustration name="moment-focus-time" width={120} className="mb-2" /> : null}
                  <p className="text-xs text-muted-foreground">{historyLoading ? "Loading sync history…" : !Array.isArray((historyData as { history?: unknown } | undefined)?.history) ? "Syncs not reported" : "No syncs yet."}</p>
                  </div>
                ) : (
                  history.map((item) => {
                    const ok = String(item.status) === "success"
                    return (
                      <div key={String(item.id)} className="flex items-center justify-between py-2 border-b border-border/50 last:border-0">
                        <div className="flex items-center gap-3">
                          {ok ? (
                            <Check className="h-4 w-4 text-success" />
                          ) : (
                            <AlertCircle className="h-4 w-4 text-destructive" />
                          )}
                          <div>
                            <p className="text-xs text-foreground">
                              {ok
                                ? `Synced ${formatCount(item.records)} records across ${formatCount(item.tables)} tables`
                                : String(item.error ?? "Sync failed")}
                            </p>
                            <p className="text-xs text-muted-foreground">
                              {formatRelative(String(item.createdAt ?? ""))} · {syncStartedBy(item.trigger)}
                            </p>
                          </div>
                        </div>
                        {reportedNumber(item.durationMs) != null ? (
                          <span className="text-xs text-muted-foreground">{Math.round(Number(item.durationMs) / 1000)}s</span>
                        ) : null}
                      </div>
                    )
                  })
                )}
              </div>
            </BandPanel>
          </div>

          <div className="min-w-0 space-y-5">
            <BandPanel title="Details">
              <div className="space-y-4 text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground">Created</span>
                  <span className="text-foreground">{formatRelative(String(source.createdAt ?? ""))}</span>
                </div>

              </div>
            </BandPanel>

            <BandPanel title="Actions">
              <div className="space-y-2">
                <Button variant="outline" size="sm" className="w-full h-9 justify-start gap-2" asChild>
                  <Link
                    href={buildWorkflowFromSourceUrl({
                      id: String(source.id),
                      name,
                      type: String(source.type ?? ""),
                      connectorId: source.connectorId ? String(source.connectorId) : undefined,
                    })}
                  >
                    <ExternalLink className="h-4 w-4" />
                    Use in a new workflow
                  </Link>
                </Button>
                {source.connectorId ? (
                  <Button variant="outline" size="sm" className="w-full h-9 justify-start gap-2" asChild>
                    <Link href={`/connectors/${String(source.connectorId)}`}>
                      <ExternalLink className="h-4 w-4" />
                      Open connected app
                    </Link>
                  </Button>
                ) : null}
                <Button
                  variant="outline"
                  size="sm"
                  className={cn(
                    "w-full h-9 justify-start gap-2 text-destructive hover:text-destructive hover:bg-destructive/10 border-destructive/30"
                  )}
                  onClick={() => setDeleteModalOpen(true)}
                >
                  <Trash2 className="h-4 w-4" />
                  Remove source
                </Button>
              </div>
            </BandPanel>
          </div>
        </div>
        </div>
      </div>

      <Dialog open={deleteModalOpen} onOpenChange={(open) => { if (!deleting) setDeleteModalOpen(open) }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Remove source</DialogTitle>
            <DialogDescription>
              Agents can no longer read {name}. Some stored copies may remain. You can&apos;t undo this here.
            </DialogDescription>
          </DialogHeader>
          {deleteError ? <p role="alert" className="text-sm text-destructive">{deleteError}</p> : null}
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="outline" disabled={deleting} onClick={() => setDeleteModalOpen(false)}>Cancel</Button>
            <Button variant="destructive" disabled={busy} onClick={() => void handleDelete()}>{deleting ? "Removing…" : "Remove source"}</Button>
          </div>
        </DialogContent>
      </Dialog>
    </AppShell>
  )
}
