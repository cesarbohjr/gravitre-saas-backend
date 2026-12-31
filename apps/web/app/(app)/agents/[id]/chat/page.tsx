"use client"

/**
 * Agent chat route — UX Reset 1.0 Phase 1A.
 *
 * Compatibility: `/agents/[id]/chat` remains. It is not a second live chat runtime.
 * The page sets agent scope and summons the canonical Gravitre AI workspace.
 */

import { TYPE } from "@/lib/design-system"
import { use, useEffect } from "react"
import Link from "next/link"
import useSWR from "swr"
import { agentDisplayName } from "@/lib/agents-roster"
import { AppShell } from "@/components/gravitre/app-shell"
import { CenteredLoader } from "@/components/gravitre/gravitre-loader"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Illustration } from "@/components/gravitre/illustration"
import { Button } from "@/components/ui/button"
import { useAuth } from "@/lib/auth-context"
import { agentsApi } from "@/lib/api"
import { useGravitreAIWorkspace } from "@/components/gravitre/ai-workspace-provider"

export default function AgentChatPage({
  params,
}: {
  params: Promise<{ id: string }>
}) {
  const { id: agentId } = use(params)
  const { user } = useAuth()
  const { data: agent, isLoading: agentLoading, error, mutate } = useSWR(
    user && agentId ? `agent/${agentId}` : null,
    () => agentsApi.get(agentId),
  )
  const { summonWorkspace, setAgentScope, canonicalPresentation, restoreFromHelper } =
    useGravitreAIWorkspace()

  useEffect(() => {
    if (!agent?.id) return
    const scope = {
      agentId: agent.id,
      name: agentDisplayName(agent.name, "this agent"),
      role: agent.role ?? null,
      responseStyle: agent.responseStyle ?? null,
    }
    setAgentScope(scope)
    summonWorkspace({
      presentation: "fullscreen",
      agentScope: scope,
    })
    return () => {
      setAgentScope(null)
    }
    // Summon once per agent id so compact/minimize on this route is not overwritten.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- agent.id is the scope key
  }, [agent?.id, agent?.name, agent?.role, agent?.responseStyle, setAgentScope, summonWorkspace])

  if (agentLoading && !agent) {
    return (
      <AppShell title="Agent chat">
        <CenteredLoader size="md" label="Loading agent chat" fill="parent" />
      </AppShell>
    )
  }

  if (!agent) {
    return (
      <AppShell title="Agent chat">
        <div className="p-6">
          <Illustration name={error ? "moment-error" : "moment-focus-time"} width={150} className="mb-4" />
          {error ? <WorkSectionErrorCard title="Could not load agent" error={error} onRetry={() => void mutate()} /> : <p className="text-sm text-[color:var(--g-text-secondary)]">This agent doesn&apos;t exist, or you don&apos;t have access to it.</p>}
          <Link href="/agents" className="mt-3 inline-block text-sm font-medium text-[color:var(--g-brand)]">
            Back to AI Team
          </Link>
        </div>
      </AppShell>
    )
  }

  return (
    <AppShell title={agentDisplayName(agent.name)}>
      <div
        className="flex min-h-0 flex-1 flex-col px-[var(--np-page-pad-sm)] py-6 sm:px-[var(--np-page-pad)]"
        data-gravitre-agent-chat-scope={agent.id}
      >
        {error ? <WorkSectionErrorCard title="Could not refresh agent" error={error} onRetry={() => void mutate()} /> : null}
        <p className={TYPE.eyebrow}>AI Team</p>
        <h1 className="mt-2 font-sans text-2xl font-medium tracking-tight text-[color:var(--g-text-primary)]">
          {agentDisplayName(agent.name)}
        </h1>
        {agent.role ? (
          <p className="mt-1 max-w-xl text-sm text-[color:var(--g-text-secondary)]">{agent.role}</p>
        ) : null}
        {canonicalPresentation === "minimized" ? (
          <div className="mt-4">
            <Button type="button" className="min-h-11" onClick={() => restoreFromHelper()}>
              Continue talking to {agentDisplayName(agent.name)}
            </Button>
          </div>
        ) : null}
      </div>
    </AppShell>
  )
}
