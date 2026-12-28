"use client"

import type { ReactNode } from "react"
import { usePathname } from "next/navigation"
import { cn } from "@/lib/utils"
import { TYPE } from "@/lib/design-system"
import { Illustration, type IllustrationName } from "@/components/gravitre/illustration"
import { resolvePageFamily, type PageFamily } from "@/lib/page-family"

export type PageHeaderFamily = Exclude<PageFamily, "immersive">

/**
 * Page intro by job (G-STRUCT A1), resolved from the route unless a page passes
 * `family`:
 *  - operating — open intro on the canvas: large title, live status line, primary
 *    actions; no divider, the attention content directly follows.
 *  - expert — a dense tool band: compact title, inline meta and tools, tabs flush
 *    below; the working area starts immediately.
 *  - standard — the operating rhythm at a quieter scale.
 */
export function GravitrePageHeader({
  title,
  description,
  icon,
  actions,
  children,
  className,
  eyebrow,
  status,
  family,
  titleScale = "default",
  art,
}: {
  title: string
  description?: string
  icon?: ReactNode
  actions?: ReactNode
  children?: ReactNode
  className?: string
  eyebrow?: string
  /** Live state line under the title (operating) or beside it (expert). */
  status?: ReactNode
  family?: PageHeaderFamily
  /** "display": the larger title and lead the Intelligence v2 designs use. */
  titleScale?: "default" | "display"
  /** Library scene for the page's hero card. With it, the header is the hero on every route. */
  art?: IllustrationName
}) {
  const pathname = usePathname() ?? ""
  const routeFamily = resolvePageFamily(pathname)
  const resolved: PageHeaderFamily = family ?? (routeFamily === "immersive" ? "standard" : routeFamily)

  if (art) {
    return (
      <div
        data-page-header-family={resolved}
        data-page-hero=""
        className={cn("min-w-0 px-[var(--np-page-pad-sm)] pb-2 pt-4 sm:px-[var(--np-page-pad)] sm:pt-6", className)}
      >
        <div className="flex min-w-0 flex-col gap-4 rounded-[20px] border border-[color:var(--g-border-subtle)] bg-[color:var(--g-surface-1)] p-4 sm:flex-row sm:items-center sm:gap-6 sm:p-5">
          <div className="h-[128px] w-full shrink-0 overflow-hidden rounded-[14px] border border-[color:var(--g-border-subtle)] sm:h-[150px] sm:w-[220px] lg:h-[166px] lg:w-[280px]">
            <Illustration name={art} width={280} priority className="!h-full !w-full rounded-none object-cover" />
          </div>
          <div className="min-w-0 flex-1">
            {eyebrow ? <p data-page-eyebrow className="font-mono text-[11px] uppercase tracking-[0.12em] text-[color:var(--g-text-muted)]">{eyebrow}</p> : null}
            <h1 className="mt-1.5 break-words text-[26px] font-semibold leading-[1.1] tracking-[-0.02em] text-[color:var(--g-text-primary)] sm:text-[32px]">
              {title}
            </h1>
            {description ? (
              <p className="mt-2 max-w-[640px] text-[15px] leading-[1.5] text-[color:var(--g-text-secondary)]">{description}</p>
            ) : null}
            {status ? <div className="mt-2 text-[13px] text-[color:var(--g-text-muted)]">{status}</div> : null}
            {children ? <div className="mt-2">{children}</div> : null}
            {actions ? <div className="mt-3.5 flex min-w-0 flex-wrap items-center gap-2">{actions}</div> : null}
          </div>
        </div>
      </div>
    )
  }

  if (resolved === "expert") {
    return (
      <div
        data-page-header-family="expert"
        className={cn(
          "min-w-0 border-b border-[color:var(--g-border-default)] bg-[color:var(--g-rail-bg)] px-[var(--np-page-pad-sm)] pt-3 sm:px-[var(--np-page-pad)]",
          children ? "pb-0" : "pb-3",
          className,
        )}
      >
        <div className="flex min-w-0 flex-col justify-between gap-2.5 pb-2.5 sm:flex-row sm:items-center">
          <div className="flex min-w-0 items-center gap-2.5">
            {icon ? (
              <div className="flex h-8 w-8 shrink-0 items-center justify-center text-[color:var(--g-text-primary)] [&_svg]:h-[18px] [&_svg]:w-[18px]">
                {icon}
              </div>
            ) : null}
            <div className="min-w-0">
              {eyebrow ? <p data-page-eyebrow className={cn(TYPE.eyebrow, "leading-none")}>{eyebrow}</p> : null}
              <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5">
                <h1 className="font-sans text-[17px] font-semibold tracking-[-0.01em] text-[color:var(--g-text-primary)]">
                  {title}
                </h1>
                {description ? (
                  <p className="hidden min-w-0 max-w-2xl truncate text-[13px] text-[color:var(--g-text-muted)] lg:block">
                    {description}
                  </p>
                ) : null}
              </div>
              {status ? <div className="mt-0.5 text-xs text-[color:var(--g-text-muted)]">{status}</div> : null}
            </div>
          </div>
          {actions ? (
            <div className="flex w-full shrink-0 flex-wrap items-center gap-2 sm:w-auto sm:justify-end">{actions}</div>
          ) : null}
        </div>
        {children}
      </div>
    )
  }

  const operating = resolved === "operating"
  const display = titleScale === "display"
  return (
    <div
      data-page-header-family={resolved}
      className={cn(
        "min-w-0 px-[var(--np-page-pad-sm)] sm:px-[var(--np-page-pad)]",
        operating ? "pb-3 pt-5 sm:pb-4 sm:pt-7" : "pb-3 pt-4 sm:pt-6",
        className,
      )}
    >
      {/* Title-led intro: no icon tile — the type carries the authority. */}
      <div className="flex min-w-0 flex-col justify-between gap-3 lg:flex-row lg:items-end">
        <div className="flex min-w-0 flex-1 items-start gap-3">
          <div className="min-w-0 space-y-1.5">
            {eyebrow ? <p data-page-eyebrow className={TYPE.eyebrow}>{eyebrow}</p> : null}
            <h1
              className={cn(
                TYPE.pageTitle,
                display && "sm:text-[34px] sm:leading-[1.1] sm:tracking-[-0.025em]",
              )}
            >
              {title}
            </h1>
            {description ? (
              <p
                className={cn(
                  TYPE.pageLead,
                  "max-w-2xl",
                  display && "max-w-[640px] sm:text-[16px] sm:leading-[1.4] sm:text-[color:var(--g-text-secondary)]",
                )}
              >
                {description}
              </p>
            ) : null}
            {status ? <div className="pt-0.5 text-[13px] text-[color:var(--g-text-muted)]">{status}</div> : null}
          </div>
        </div>
        {actions ? (
          <div className="flex w-full shrink-0 flex-wrap items-center gap-2 lg:w-auto lg:justify-end">{actions}</div>
        ) : null}
      </div>
      {children ? <div className="mt-3">{children}</div> : null}
    </div>
  )
}

/** Stable status dot; activity belongs in the run path, not ambient chrome. */
export function LiveStatus({ children, tone = "live" }: { children: ReactNode; tone?: "live" | "idle" | "attention" }) {
  return (
    <span className="inline-flex items-start gap-2">
      <span className="relative mt-[0.5lh] flex h-2 w-2 shrink-0 -translate-y-1/2" aria-hidden>
        <span
          className={cn(
            "relative inline-flex h-2 w-2 rounded-full",
            tone === "live" && "bg-[color:var(--g-brand)]",
            tone === "idle" && "bg-muted-foreground/50",
            tone === "attention" && "bg-warning",
          )}
        />
      </span>
      <span className="min-w-0">{children}</span>
    </span>
  )
}
