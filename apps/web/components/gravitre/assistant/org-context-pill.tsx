"use client"

import Link from "next/link"
import useSWR from "swr"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { assistantApi } from "@/lib/api"
import { CONTEXT_HELP_HREF } from "@/lib/context-sources"
import { getSelectedOrgFromStorage } from "@/lib/org-context"

function Names({ title, count, names }: { title: string; count: number; names: string[] }) {
  return (
    <div>
      <p className="font-medium text-foreground">
        {title} <span className="tabular-nums text-muted-foreground">{count}</span>
      </p>
      <ul className="mt-1 space-y-0.5 text-muted-foreground">
        {names.slice(0, 5).map((name, index) => (
          <li key={`${name}-${index}`} className="truncate">{name}</li>
        ))}
      </ul>
    </div>
  )
}

/** What the workspace has that an answer can draw on. Opens to name the agents, workflows and apps. */
export function OrgContextPill() {
  const { data } = useSWR("assistant-org-context", () => assistantApi.orgContext(), { revalidateOnFocus: false })
  if (!data?.counts) return null
  const { counts, agents = [], workflows = [], connectors = [] } = data
  const workspace = getSelectedOrgFromStorage()?.name?.trim()
  const apps = counts.connectors
  const line = apps
    ? `Across ${workspace ? `${workspace}’s` : "your"} ${apps} connected ${apps === 1 ? "app" : "apps"}`
    : "No apps connected yet"

  return (
    <Popover>
      <PopoverTrigger type="button" className="rounded-sm underline-offset-2 hover:underline">
        {line}
      </PopoverTrigger>
      <PopoverContent align="center" className="w-80 text-[13px]">
        <div className="grid grid-cols-3 gap-3">
          <Names title="Agents" count={counts.agents} names={agents.map((agent) => agent.name)} />
          <Names title="Workflows" count={counts.workflows} names={workflows.map((workflow) => workflow.name)} />
          <Names
            title="Apps"
            count={apps}
            names={connectors.map((app) => (app.type || app.name).replace(/[_-]+/g, " "))}
          />
        </div>
        <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 border-t border-border pt-3">
          <Link href={CONTEXT_HELP_HREF} className="underline underline-offset-2">
            How Gravitre uses your context
          </Link>
          {apps ? null : (
            <Link href="/connectors" className="underline underline-offset-2">
              Connect an app
            </Link>
          )}
        </p>
      </PopoverContent>
    </Popover>
  )
}
