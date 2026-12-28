"use client"

import { Shield, Plug, BookOpen, Brain } from "lucide-react"
import { AgentConnectorRecommendations } from "@/components/connectors/agent-connector-recommendations"
import type { AgentConnectorProfile } from "@/types/api"
import { appDisplayName, permissionPhrase } from "@/lib/agents-roster"
import { cn } from "@/lib/utils"

type AgentCapabilitiesCardProps = {
  connectorProfile?: AgentConnectorProfile
  capabilities?: string[]
  permissions?: string[]
  systems?: string[]
  memoryCount?: number
  advisoryOnly?: boolean
  className?: string
}

export function AgentCapabilitiesCard({
  connectorProfile,
  capabilities = [],
  permissions = [],
  systems = [],
  memoryCount,
  advisoryOnly = false,
  className,
}: AgentCapabilitiesCardProps) {
  const reads = capabilities.map(permissionPhrase)
  const writes = permissions.map(permissionPhrase)

  return (
    <section className={cn("space-y-3", className)} aria-labelledby="agent-capabilities-heading">
      <h2 id="agent-capabilities-heading" className="text-sm font-semibold text-foreground">
        What it can use
      </h2>

      {advisoryOnly ? (
        <p className="border-l-2 border-warning py-1 pl-3 text-xs text-foreground">
          This agent can recommend and analyze, but it can&apos;t make changes.
        </p>
      ) : null}

      <div className="grid gap-px border-y border-[color:var(--g-border-default)] bg-[color:var(--g-border-subtle)] sm:grid-cols-2">
        <CapabilityBlock
          icon={BookOpen}
          title="Can read"
          items={reads}
          empty="Nothing in your apps yet"
        />
        <CapabilityBlock
          icon={Shield}
          title="Can change, with approval where your rules ask for it"
          items={writes}
          empty="Nothing in your apps yet"
        />
        <CapabilityBlock
          icon={Plug}
          title="Apps"
          items={systems.map(appDisplayName)}
          empty="No apps allowed yet. It can still answer questions, plan and draft."
        />
        <CapabilityBlock
          icon={Brain}
          title="Memory"
          items={typeof memoryCount === "number" && Number.isFinite(memoryCount) && memoryCount >= 0 ? [`${memoryCount} ${memoryCount === 1 ? "memory" : "memories"}`] : []}
          empty="Shows after the agent's first run"
        />
      </div>
      {connectorProfile ? <AgentConnectorRecommendations profile={connectorProfile} /> : null}
    </section>
  )
}

function CapabilityBlock({
  icon: Icon,
  title,
  items,
  empty,
}: {
  icon: React.ComponentType<{ className?: string }>
  title: string
  items: string[]
  empty: string
}) {
  return (
    <div className="bg-background px-3 py-3">
      <div className="mb-1.5 flex items-center gap-2 text-xs font-semibold text-muted-foreground">
        <Icon className="h-3.5 w-3.5" />
        {title}
      </div>
      {items.length > 0 ? (
        <ul className="space-y-1 text-sm text-foreground">
          {items.map((item) => (
            <li key={item} className="break-words text-pretty">
              {item}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">{empty}</p>
      )}
    </div>
  )
}
