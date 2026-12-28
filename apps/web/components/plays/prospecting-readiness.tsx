"use client"

import Link from "next/link"
import { ShieldCheck, PlugZap, Database, Workflow } from "lucide-react"
import { Button } from "@/components/ui/button"

/** No example results or readiness claims. Live execution remains gated by canonical workflows. */
export function ProspectingReadiness({ workflowCount }: { workflowCount: number }) {
  const steps = [
    { title: "Prospect list", detail: "Ask Gravitre support to turn on the prospect list for this workspace", icon: Database },
    { title: "Contact data apps", detail: "Connect Hunter, Emailable and Apollo. Snov and MillionVerifier are optional", icon: PlugZap },
    { title: "Workflow", detail: workflowCount ? `${workflowCount} ${workflowCount === 1 ? "workflow" : "workflows"} linked. Review what each one may do` : "Link a prospecting workflow", icon: Workflow },
    { title: "Contact review", detail: "A person checks identity, email, source permission and consent (CASL) for each contact", icon: ShieldCheck },
  ]
  return (
    <section className="rounded-[12px] border border-divide bg-[color:var(--g-surface-1)] p-4" aria-label="Prospecting setup requirements">
      <h2 className="text-[15px] font-semibold">Prospecting setup</h2>
      <p className="mt-1 text-xs leading-5 text-muted-foreground">
        Find and qualify businesses, then review contacts before anything reaches your CRM. This play does not send email.
      </p>
      <ol className="mt-4 space-y-3">
        {steps.map(({ title, detail, icon: Icon }, index) => (
          <li key={title} className="flex items-start gap-3">
            <span className="rounded-md bg-[color:var(--g-surface-2)] p-2"><Icon className="size-4" aria-hidden /></span>
            <div className="min-w-0">
              <p className="text-sm font-medium">{index + 1}. {title}</p>
              <p className="text-xs text-muted-foreground">{detail}</p>
            </div>
          </li>
        ))}
      </ol>
      <div className="mt-4 flex flex-wrap gap-2">
        <Button variant="outline" size="sm" asChild><Link href="/connectors">Manage connections</Link></Button>
        <Button variant="outline" size="sm" asChild><Link href="/workflows">Review workflows</Link></Button>
      </div>
    </section>
  )
}
