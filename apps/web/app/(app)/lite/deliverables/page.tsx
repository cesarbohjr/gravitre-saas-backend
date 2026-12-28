"use client"

import { useState } from "react"
import useSWR from "swr"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Icon } from "@/lib/icons"
import { cn } from "@/lib/utils"
import { liteApi } from "@/lib/api"
import { useAuth } from "@/lib/auth-context"
import { toast } from "@/components/agents/overlays/toast"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { plainLabel } from "@/lib/display-names"
import { LitePageShell } from "@/components/gravitre/lite-page-shell"

/** Files are named by the system ("sla_rescue_output_21ec275f.json"); people see the words. The download keeps its name. */
function fileTitle(name: string): string {
  return plainLabel(name.replace(/\.[a-z0-9]{1,5}$/i, "").replace(/[_-][0-9a-f]{8,}(?:-[0-9a-f-]+)?$/i, ""), "Result file")
}

/** A file type as people say it: "application/json" is a data file. */
function fileKind(type: string | null | undefined): string {
  const kind = (type ?? "").split("/").pop()!.split(";")[0].toLowerCase()
  const known: Record<string, string> = { json: "Data file", csv: "CSV", pdf: "PDF", plain: "Text", markdown: "Text", html: "Web page" }
  return known[kind] ?? ((type ?? "").includes("/") ? "File" : plainLabel(type))
}

export default function LiteDeliverablesPage() {
  const { user, loading } = useAuth()
  const { data, isLoading, error, mutate } = useSWR(
    user ? ["lite-deliverables", user.id] : null,
    () => liteApi.listDeliverables(),
    { revalidateOnFocus: false, refreshInterval: 15000 },
  )
  const [downloadingId, setDownloadingId] = useState<string | null>(null)

  const handleDownload = async (id: string, name: string) => {
    setDownloadingId(id)
    try {
      const response = await liteApi.downloadDeliverable(id)
      if (!response.ok) {
        throw new Error("Download failed")
      }
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement("a")
      anchor.href = url
      anchor.download = name || "deliverable.json"
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      URL.revokeObjectURL(url)
      toast.success("Download started")
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Unable to download")
    } finally {
      setDownloadingId(null)
    }
  }

  if (!loading && !isLoading && !user) {
    return (
      <LitePageShell title="Deliverables" description="Sign in to continue." art="moment-inbox-zero">
        <p className="text-sm text-muted-foreground">Sign in required.</p>
      </LitePageShell>
    )
  }

  const deliverables = data?.deliverables ?? []

  return (
    <LitePageShell
      title="Deliverables"
      description="Finished work you can download."
      art="moment-inbox-zero"
      loading={loading || isLoading}
      loadingLabel="Loading deliverables"
    >
      {error ? <WorkSectionErrorCard title="Could not load deliverables" message={error instanceof Error ? error.message : "Try again to retrieve the latest data."} onRetry={() => void mutate()} /> : null}
      <div className="divide-y divide-divide overflow-hidden rounded-[16px] empty:hidden border border-divide bg-[color:var(--g-surface-1)] px-4 sm:px-5">
        {deliverables.map((item) => (
          <div key={item.id} className="py-4">
            <div className="flex min-w-0 flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0 flex-1">
                <p className="break-words font-medium">{fileTitle(item.name)}</p>
                {item.task_name ? <p className="break-words text-xs text-muted-foreground">{plainLabel(item.task_name)}</p> : null}
                <div className="mt-1 flex items-center gap-2">
                  <Badge variant="outline" className="text-xs">
                    {fileKind(item.type)}
                  </Badge>
                  {item.size_bytes == null ? null : (
                    <span className="text-xs text-muted-foreground">{`${Math.max(1, Math.round(item.size_bytes / 1024))} KB`}</span>
                  )}
                </div>
              </div>
              <Button
                className="min-h-11 shrink-0 gap-2"
                onClick={() => handleDownload(item.id, item.name)}
                disabled={Boolean(downloadingId)}
              >
                <Icon
                  name="download"
                  size="sm"
                  className={cn(downloadingId === item.id && "animate-pulse motion-reduce:animate-none")}
                />
                {downloadingId === item.id ? "Downloading..." : "Download"}
              </Button>
            </div>
          </div>
        ))}
        {!error && !deliverables.length ? (
          <div className="p-8 text-center text-sm text-muted-foreground">
            Finished work appears here.
          </div>
        ) : null}
      </div>
    </LitePageShell>
  )
}
