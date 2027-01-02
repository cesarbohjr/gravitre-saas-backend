"use client"

/** The decision card for plans and for things Gravitre creates. Approving stays with the caller. */

import { cn } from "@/lib/utils"
import { NucleoApproval } from "@/components/icons/nucleo/semantic"

export function PlanApprovalChrome({
  title,
  status,
  children,
  footer,
  className,
}: {
  title: string
  /** A short state such as "Needs approval". */
  status?: string
  children?: React.ReactNode
  footer?: React.ReactNode
  className?: string
}) {
  return (
    <div className={cn("gc-ok not-prose", className)}>
      <div className="gc-ok-h">
        <span className="ic">
          <NucleoApproval className="h-4 w-4" aria-hidden />
        </span>
        <div>
          <p>{title}</p>
        </div>
        {status ? <span className="gc-pill">{status}</span> : null}
      </div>
      <div className="gc-ok-b">{children}</div>
      {footer ? <div className="gc-ok-f">{footer}</div> : null}
    </div>
  )
}
