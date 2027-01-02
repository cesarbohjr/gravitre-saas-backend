"use client"

import { cn } from "@/lib/utils"

/** What Gravitre is doing right now: its mark moving, and the real status words. Never invents reasoning. */
export function ThinkingRow({ label, active = true, className }: { label: string; active?: boolean; className?: string }) {
  return (
    <div className={cn("gc-think not-prose", className)} role="status" aria-live="polite" aria-label={label}>
      {active ? (
        <span className="gc-orb" aria-hidden>
          <b />
          <b />
        </span>
      ) : null}
      <span className={active ? "gc-shim" : undefined}>{label}</span>
    </div>
  )
}
