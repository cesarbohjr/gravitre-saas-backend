import Link from "next/link"
import type { ReactNode } from "react"
import { ArrowLeft } from "lucide-react"
import { cn } from "@/lib/utils"
import "./page-hero.css"

export type HeroTone = "green" | "amber" | "red"
export type HeroStat = {
  label: string
  /** A reported number or fact. Null while loading. Undefined when it wasn't reported: the tile is left out. */
  value: string | number | null | undefined
  tone?: HeroTone
}

const TILE: Record<HeroTone, string> = {
  green: "bg-[color:var(--g-brand-surface)] [&>dt]:text-[color:var(--g-brand-active)] dark:[&>dt]:text-[color:var(--g-brand)]",
  amber: "bg-warning/10 [&>dt]:text-[color:var(--warning-text)]",
  red: "bg-destructive/10 [&>dt]:text-destructive",
}
const PILL: Record<HeroTone, string> = {
  green: "bg-[color:var(--g-brand-surface)] text-[color:var(--g-brand-active)] dark:text-[color:var(--g-brand)]",
  amber: "bg-warning/10 text-[color:var(--warning-text)]",
  red: "bg-destructive/10 text-destructive",
}

/** A status pill beside the title: a dot and plain words. */
export function HeroPill({ tone, children }: { tone?: HeroTone; children: ReactNode }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[13px] font-semibold", tone ? PILL[tone] : "bg-[color:var(--g-surface-2)] text-foreground")}>
      <span className="size-2 rounded-full bg-current" aria-hidden />
      {children}
    </span>
  )
}

function HeroStats({ stats }: { stats: HeroStat[] }) {
  const shown = stats.filter((stat) => stat.value !== undefined).slice(0, 4)
  if (!shown.length) return null
  return (
    <dl className={cn("grid gap-2.5", shown.length === 1 ? "max-w-[240px]" : "grid-cols-2 sm:grid-cols-[repeat(auto-fit,minmax(140px,1fr))]")}>
      {shown.map((stat) => (
        <div key={stat.label} className={cn("flex min-w-0 flex-col-reverse justify-end gap-1 rounded-[12px] px-4 py-3.5", stat.tone ? TILE[stat.tone] : "bg-[color:var(--g-surface-2)]")}>
          <dt className="text-[13px] text-[color:var(--g-text-secondary)]">{stat.label}</dt>
          <dd className="flex min-h-[30px] items-center break-words text-[22px] font-semibold leading-tight tracking-[-0.02em] tabular-nums text-foreground sm:text-[26px]">
            {stat.value === null ? <span className="h-6 w-7 rounded-md bg-[color:var(--g-border-default)]" role="img" aria-label="Loading" /> : stat.value}
          </dd>
        </div>
      ))}
    </dl>
  )
}

/**
 * The hero card every main page opens with: illustration, short eyebrow naming the area, title, one
 * sentence, then buttons. Stat tiles go in as children, only where the numbers are real.
 */
export function PageHero({
  art,
  eyebrow,
  title,
  description,
  actions,
  back,
  pills,
  stats,
  note,
  buttons,
  compact = false,
  className,
  children,
}: {
  /** File name in /public/illustrations, without the extension (decorative), or one of the drawn scenes. */
  art: ReactNode
  eyebrow: string
  title: string
  description?: string
  actions?: ReactNode
  /** Detail pages: where the back link goes. */
  back?: { href: string; label: string }
  /** Detail pages: status under the title. */
  pills?: ReactNode
  /** Up to four tiles, real numbers only. */
  stats?: HeroStat[]
  note?: string | null
  /** Buttons under the tiles, for pages with more than fits beside the title. */
  buttons?: ReactNode
  compact?: boolean
  className?: string
  children?: ReactNode
}) {
  return (
    <header
      data-page-hero={compact ? "compact" : ""}
      className={cn(
        "grid items-center rounded-[20px] border border-divide bg-[color:var(--g-surface-1)]",
        compact
          ? "grid-cols-[72px_minmax(0,1fr)] gap-x-4 gap-y-3 p-3 sm:grid-cols-[176px_minmax(0,1fr)] sm:gap-x-6 sm:p-4"
          : "gap-x-7 gap-y-5 p-3.5 sm:p-5 lg:grid-cols-[340px_minmax(0,1fr)]",
        className,
      )}
    >
      <div
        className={cn(
          "relative overflow-hidden rounded-[14px] border border-divide bg-[color:var(--g-surface-2)]",
          compact ? "h-[72px] sm:h-[112px]" : cn(typeof art === "string" ? "h-[120px] sm:h-[150px]" : "h-[190px] sm:h-[240px]", "lg:h-full lg:min-h-[208px]"),
        )}
      >
        {typeof art === "string" ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={`/illustrations/${art}.svg`} alt="" className="block h-full w-full object-cover" />
        ) : (
          art
        )}
      </div>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
          <div className="min-w-0">
            {back ? (
              <div className="flex flex-wrap items-center gap-x-3.5">
                <Link href={back.href} className="inline-flex min-h-11 items-center gap-1.5 text-[13px] text-[color:var(--g-text-secondary)] hover:text-foreground">
                  <ArrowLeft className="size-4" aria-hidden />
                  {back.label}
                </Link>
                <p className="page-hero-eyebrow">{eyebrow}</p>
              </div>
            ) : (
              <p className="page-hero-eyebrow">{eyebrow}</p>
            )}
            <h1
              className={cn(
                "mt-1.5 break-words font-semibold leading-[1.12] tracking-[-0.02em] text-foreground",
                compact ? "text-[22px] sm:text-[28px]" : "text-[28px] sm:text-[34px]",
              )}
            >
              {title}
            </h1>
            {pills ? <div className="mb-3 mt-2.5 flex flex-wrap items-center gap-2">{pills}</div> : null}
            {description ? (
              <p className="mt-1.5 max-w-[560px] text-[15px] leading-normal text-[color:var(--g-text-secondary)]">{description}</p>
            ) : null}
          </div>
          {actions && !compact ? <div className="flex flex-wrap items-center gap-2.5">{actions}</div> : null}
          {actions && compact ? <div className="hidden flex-wrap items-center gap-2.5 sm:flex">{actions}</div> : null}
        </div>
        {!compact && stats?.length ? <div className="mt-5"><HeroStats stats={stats} /></div> : null}
        {note ? <p className="mt-3 text-[13px] text-[color:var(--g-text-secondary)]">{note}</p> : null}
        {!compact && buttons ? <div className="mt-5 flex flex-wrap items-center gap-2.5 [&_[data-slot=button]]:h-11 [&_[data-slot=button]]:px-4 [&_[data-slot=button]]:text-sm">{buttons}</div> : null}
        {!compact && children ? <div className="mt-5">{children}</div> : null}
      </div>
      {compact && (children || actions) ? (
        <div className={cn("col-span-full", !children && "sm:hidden")}>
          {actions ? <div className="mb-3 flex flex-wrap gap-2.5 sm:hidden">{actions}</div> : null}
          {children}
        </div>
      ) : null}
    </header>
  )
}
