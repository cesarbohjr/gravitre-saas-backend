"use client"

import { useState } from "react"
import Link from "next/link"
import useSWR from "swr"
import { Button } from "@/components/ui/button"
import { WorkDecisionDialog } from "@/components/gravitre/work-decision-dialog"
import { useAuth } from "@/lib/auth-context"
import { fetcher } from "@/lib/fetcher"
import { useOrgAdmin } from "@/lib/use-org-admin"

type HeldEvents = { waiting: number; not_started: number }

const events = (n: number) => (n === 1 ? "1 event" : `${n} events`)

/** Events that arrived while this workflow had a run open. Says nothing when there are none. */
export function HeldEventsNote({ workflowId }: { workflowId: string }) {
  const { user } = useAuth()
  const { isAdmin } = useOrgAdmin()
  const [asking, setAsking] = useState(false)
  const url = `/api/workflows/${encodeURIComponent(workflowId)}/held-events`
  const { data, error, mutate } = useSWR<HeldEvents>(user ? url : null, (u: string) => fetcher<HeldEvents>(u), {
    refreshInterval: 15000,
  })
  if (error && !data) {
    return <p role="status" className="text-sm text-muted-foreground">Couldn&apos;t check for waiting events.</p>
  }
  if (!data?.waiting && !data?.not_started) return null
  return (
    <section aria-label="Waiting events" className="border-b border-divide py-4">
      {data.waiting ? (
        <>
          <h2 className="text-base font-medium">{events(data.waiting)} waiting</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            This workflow runs one at a time. Events start in the order they arrived, when nothing else is running or waiting for approval.
          </p>
          {isAdmin ? (
            <Button size="sm" variant="outline" className="mt-3" onClick={() => setAsking(true)}>
              Discard waiting events
            </Button>
          ) : null}
        </>
      ) : null}
      {data.not_started ? (
        <p className="mt-2 text-sm text-muted-foreground">
          {events(data.not_started)} couldn&apos;t start in the last 7 days.
          {isAdmin ? <> <Link className="text-primary underline-offset-4 hover:underline" href="/audit">See why in the audit log</Link></> : null}
        </p>
      ) : null}
      {asking ? (
        <WorkDecisionDialog
          title="Discard the waiting events?"
          description="They won't start, and this can't be undone. One that's already starting or running carries on."
          actionLabel="Discard"
          cancelLabel="Go back"
          busyLabel="Discarding…"
          destructive
          onCancel={() => setAsking(false)}
          onConfirm={async () => {
            await fetcher(url, { method: "DELETE" })
            await mutate()
          }}
        />
      ) : null}
    </section>
  )
}
