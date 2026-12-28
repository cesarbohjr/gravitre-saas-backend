"use client"

/**
 * Lite pages share Admin chrome (AppShell + PageHero). Content stays simplified;
 * only nav IA and page body differ from Admin hubs.
 */

import { AppShell } from "@/components/gravitre/app-shell"
import { PageHero } from "@/components/gravitre/page-hero"
import { CenteredLoader } from "@/components/gravitre/gravitre-loader"

interface LitePageShellProps {
  title: string
  description?: string
  /** Illustration for the hero card, by file name in /public/illustrations. */
  art: string
  actions?: React.ReactNode
  headerChildren?: React.ReactNode
  loading?: boolean
  loadingLabel?: string
  children: React.ReactNode
}

export function LitePageShell({
  title,
  description,
  art,
  actions,
  headerChildren,
  loading = false,
  loadingLabel = "Loading",
  children,
}: LitePageShellProps) {
  if (loading) {
    return (
      <AppShell title={title}>
        <CenteredLoader size="lg" label={loadingLabel} fill="parent" />
      </AppShell>
    )
  }

  return (
    <AppShell title={title}>
      <div className="flex flex-col gap-4 px-4 py-4 sm:gap-5 sm:px-6 sm:py-6">
        <PageHero compact art={art} eyebrow="Lite" title={title} description={description} actions={actions}>
          {headerChildren}
        </PageHero>
        {children}
      </div>
    </AppShell>
  )
}
