"use client"

import { useEffect } from "react"
import type { ProposedWrite, ProposedWriteEntry } from "@/lib/proposed-writes"

function Entries({ label, entries }: { label: string; entries: ProposedWriteEntry[] }) {
  if (entries.length === 0) return null
  return (
    <div>
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      <dl className="mt-1 grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
        {entries.map((e) => (
          <div key={e.key} className="contents">
            <dt className="font-mono text-xs text-muted-foreground">{e.key}</dt>
            <dd className="whitespace-pre-wrap break-all font-mono text-xs text-foreground" data-exact-value="">{e.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

/**
 * The exact writes this approval seals. Calls onShown(writesKey) once they are on screen, which is
 * what makes Approve usable: until then the approver hasn't seen what they would be approving.
 */
export function ProposedWritesPanel({
  writes,
  writesKey,
  onShown,
}: {
  writes: ProposedWrite[]
  writesKey: string
  onShown: (key: string) => void
}) {
  useEffect(() => {
    onShown(writesKey)
  }, [writesKey, onShown])
  return (
    <section aria-label="Changes this approval allows" data-proposed-writes={writes.length} className="space-y-3">
      <p className="text-sm font-medium text-foreground">
        {writes.length === 1 ? "Approving allows exactly this change:" : `Approving allows exactly these ${writes.length} changes:`}
      </p>
      <ol className="space-y-3">
        {writes.map((w) => (
          <li key={`${w.nodeId}:${w.fingerprint}`} className="space-y-2 rounded-md border border-border p-3" data-proposed-write={w.nodeId}>
            <p className="text-sm">
              <span className="text-muted-foreground">Action </span>
              <span className="font-mono font-medium text-foreground">{w.action}</span>
            </p>
            <Entries label="Record" entries={w.target} />
            <Entries label="Fields and values" entries={w.fields} />
            <Entries label="Sent through (not part of the approval)" entries={w.routing} />
            {w.hasHiddenCharacters ? (
              <p className="text-xs font-medium text-foreground" data-hidden-characters="">
                Contains characters that are normally invisible, shown as ⟦U+…⟧.
              </p>
            ) : null}
            <p className="text-xs text-muted-foreground">
              Fingerprint{" "}
              <span
                className="font-mono text-foreground"
                title={w.fingerprint}
                aria-label={`Fingerprint, first ${w.fingerprintShort.length} characters: ${w.fingerprintShort}`}
              >
                {w.fingerprintShort}
              </span>
              {w.fingerprintShort.length < w.fingerprint.length ? <span> (shortened)</span> : null}
            </p>
          </li>
        ))}
      </ol>
    </section>
  )
}
