"use client"

import Link from "next/link"
import { useParams } from "next/navigation"
import useSWR from "swr"
import { AppShell } from "@/components/gravitre/app-shell"
import { GravitrePageHeader } from "@/components/gravitre/nodus-product"
import { Button } from "@/components/ui/button"
import { fetcher } from "@/lib/fetcher"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Illustration } from "@/components/gravitre/illustration"
import { SupportReference } from "@/components/gravitre/support-reference"
import { resultStateLabel } from "@/components/plays/play-results"
import { vendorName } from "@/components/plays/plays-board-model"
import { plainLabel } from "@/lib/display-names"
import { ArrowLeft, CheckCircle2, Clock3, XCircle } from "lucide-react"

type Evidence = {
  metric?: { key?: string; baseline?: number; result?: number; delta?: number; unit?: string; currency?: string; measuredAt?: string }
  play?: { key?: string; runId?: string; installationId?: string }
  workflow?: { id?: string; runId?: string }
  governance?: { approvalStatus?: string; requiredApprovals?: number; approvals?: Array<Record<string, unknown>> }
  sourceRecords?: Array<{ system?: string; record_type?: string; record_id?: string }>
  verification?: { state?: string; method?: string; verified?: boolean; confidence?: number }
  attribution?: { type?: string; weight?: number }
  truth?: { executionSuccessIsBusinessSuccess?: boolean; sourceOfRecordRequiredForVerifiedSuccess?: boolean }
}
type Payload = { playKey: string; evidence: Evidence }

const FACT = "text-xs font-medium text-muted-foreground"

export default function PlayResultEvidencePage() {
  const params = useParams<{ key: string; outcomeId: string }>()
  const { data, error } = useSWR<Payload>(`/api/plays/${params.key}/outcomes/${params.outcomeId}/evidence`, fetcher)
  const e = data?.evidence
  const failed = e?.verification?.state === "VERIFIED FAILURE"
  const verified = Boolean(e?.verification?.verified) && !failed
  const metric = e?.metric
  return <AppShell title="Result"><div className="mx-auto max-w-4xl">
    <GravitrePageHeader eyebrow="Play" title="Result" description="What changed, and what confirms it." actions={<Button variant="ghost" size="sm" asChild><Link href={`/plays/${params.key}`}><ArrowLeft className="size-4" />Back to play</Link></Button>} />
    <div className="space-y-4 px-[var(--np-page-pad-sm)] pb-8 sm:px-[var(--np-page-pad)]">
      {error ? <div className="space-y-4 pt-2"><Illustration name="moment-error" width={160} /><WorkSectionErrorCard title="Could not load this result" message="Refresh to try again, or go back to the play." /></div> : !e ? <p className="text-sm text-muted-foreground">Loading result…</p> : <>
        <section className="border-b border-divide py-5">
          <div className="flex items-center gap-2">{verified ? <CheckCircle2 className="size-5 text-success" aria-hidden /> : failed ? <XCircle className="size-5 text-destructive" aria-hidden /> : <Clock3 className="size-5 text-muted-foreground" aria-hidden />}<h2 className="font-semibold">{resultStateLabel(e.verification?.state)}</h2></div>
          {verified || failed ? null : <p className="mt-1 text-sm text-muted-foreground">This isn&apos;t counted as a result until the connected app confirms it.</p>}
          <div className="mt-4 grid gap-3 sm:grid-cols-3">
            <div><p className={FACT}>Measure</p><p className="text-sm font-medium">{plainLabel(metric?.key, "Not measured")}</p></div>
            <div><p className={FACT}>Change</p><p className="text-sm font-medium">{typeof metric?.delta === "number" ? `${metric.currency ? `${metric.currency} ` : ""}${metric.delta.toLocaleString()}` : "Not measured"}</p></div>
            <div><p className={FACT}>Confirmed by</p><p className="text-sm font-medium">{plainLabel(e.verification?.method, "Not confirmed yet")}</p></div>
          </div>
        </section>
        <section className="grid gap-4 border-b border-divide py-5 sm:grid-cols-2">
          <div><p className={FACT}>Approval</p><p className="mt-1 text-sm font-medium">{plainLabel(e.governance?.approvalStatus, "Not recorded")}</p><p className="mt-1 text-sm text-muted-foreground">Required approvals: {typeof e.governance?.requiredApprovals === "number" ? e.governance.requiredApprovals : "Not reported"}</p></div>
          <div><p className={FACT}>Records checked</p>{e.sourceRecords?.length ? <ul className="mt-1 space-y-1">{e.sourceRecords.map((r, i) => <li key={i} className="text-sm">{r.system ? vendorName(r.system) : "Connected app"} · {plainLabel(r.record_type, "Record").toLowerCase()}</li>)}</ul> : <p className="mt-1 text-sm text-muted-foreground">No records attached yet.</p>}</div>
        </section>
        <SupportReference ids={{ "Play run": e.play?.runId, "Workflow run": e.workflow?.runId, Result: params.outcomeId, ...Object.fromEntries((e.sourceRecords ?? []).map((r, i) => [`Record ${i + 1}`, r.record_id])) }} />
      </>}
    </div>
  </div></AppShell>
}
