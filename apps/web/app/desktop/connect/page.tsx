"use client"

import { Suspense } from "react"
import { DesktopConnectInner } from "@/components/connect/desktop-connect"

// Only the page's default export lives here: Next.js rejects other exports from a page module at build time.
export default function DesktopConnectPage() {
  return (
    <Suspense fallback={<div className="p-6 text-sm text-muted-foreground">Loading…</div>}>
      <DesktopConnectInner />
    </Suspense>
  )
}
