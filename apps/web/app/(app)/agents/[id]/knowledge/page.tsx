"use client"

import { useSharedAgentsLocked } from "@/lib/use-shared-agents-locked"
import { use, useMemo, useState, useEffect, Suspense } from "react"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { motion, AnimatePresence, useReducedMotion } from "framer-motion"
import useSWR from "swr"
import { toast } from "@/components/agents/overlays/toast"
import { agentDisplayName } from "@/lib/agents-roster"
import { AppShell } from "@/components/gravitre/app-shell"
import { GravitreMetric, GravitrePageHeader } from "@/components/gravitre/nodus-product"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Illustration } from "@/components/gravitre/illustration"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { Icon } from "@/lib/icons"
import { NavDatabase } from "@/components/icons/nodus-nav/outline"
import { cn } from "@/lib/utils"
import { STATUS } from "@/lib/design-system"
import { useAuth } from "@/lib/auth-context"
import { agentsApi, trainingApi } from "@/lib/api"
import type { CustomInstruction } from "@/types/api"
import { useAgentKnowledge, type AgentKnowledgeTab } from "@/components/agents/knowledge/use-agent-knowledge"
import { AgentKnowledgeSourcesTab } from "@/components/agents/knowledge/agent-knowledge-sources-tab"
import { AgentKnowledgeExpertPacksTab } from "@/components/agents/knowledge/agent-knowledge-expert-packs-tab"
import { AgentKnowledgeRetrievalTab } from "@/components/agents/knowledge/agent-knowledge-retrieval-tab"
import { AgentKnowledgeAddSheet } from "@/components/agents/knowledge/agent-knowledge-add-sheet"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"

const TABS: { id: AgentKnowledgeTab; label: string }[] = [
  { id: "sources", label: "Sources" },
  { id: "expert-packs", label: "Expert packs" },
  { id: "instructions", label: "Instructions" },
  { id: "retrieval", label: "Test it" },
]

function AgentKnowledgePageBody({ agentId }: { agentId: string }) {
  const reduced = useReducedMotion()
  const router = useRouter()
  const searchParams = useSearchParams()
  const { user } = useAuth()
  const tabParam = searchParams.get("tab") as AgentKnowledgeTab | null
  const [activeTab, setActiveTab] = useState<AgentKnowledgeTab>(
    tabParam && TABS.some((t) => t.id === tabParam) ? tabParam : "sources",
  )
  const [addOpen, setAddOpen] = useState(false)
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false)
  const locked = useSharedAgentsLocked()
  const [itemToDelete, setItemToDelete] = useState<{ id: string; name: string } | null>(null)
  const [mutatingId, setMutatingId] = useState<string | null>(null)

  useEffect(() => {
    if (tabParam && TABS.some((t) => t.id === tabParam)) {
      setActiveTab(tabParam)
    }
  }, [tabParam])

  function selectTab(tab: AgentKnowledgeTab) {
    setActiveTab(tab)
    router.replace(`/agents/${agentId}/knowledge?tab=${tab}`, { scroll: false })
  }

  const { data: agent, isLoading: agentLoading, error: agentError, mutate: mutateAgent } = useSWR(
    user && agentId ? `agent/${agentId}` : null,
    () => agentsApi.get(agentId),
    { revalidateOnFocus: false },
  )

  const workspace = useAgentKnowledge(agentId, agentDisplayName(agent?.name), agent?.department)

  const { data: instructionsData, mutate: mutateInstructions, error: instructionsError, isLoading: instructionsLoading } = useSWR(
    user ? `agent/${agentId}/instructions` : null,
    () => trainingApi.listInstructions(),
  )
  const instructions = instructionsData?.instructions ?? []

  const kpiTone = useMemo(() => {
    const health = workspace.summary.healthLabel.toLowerCase()
    if (health === "good" || health === "fresh" || health === "ready") return "emerald"
    if (health === "stale") return "amber"
    if (health === "failed" || health === "expired") return "red"
    return "neutral"
  }, [workspace.summary.healthLabel])

  async function handleToggleInstruction(instruction: CustomInstruction) {
    if (mutatingId) return
    try {
      setMutatingId(instruction.id)
      await trainingApi.updateInstruction(instruction.id, { is_active: !instruction.is_active })
      toast.success(instruction.is_active ? "Instruction turned off" : "Instruction turned on")
      await mutateInstructions()
    } catch {
      toast.error("Could not update this instruction")
    } finally {
      setMutatingId(null)
    }
  }

  async function confirmDelete() {
    if (!itemToDelete || mutatingId) return
    try {
      setMutatingId(itemToDelete.id)
      await trainingApi.deleteInstruction(itemToDelete.id)
      toast.success("Instruction deleted")
      setItemToDelete(null)
      setDeleteDialogOpen(false)
      await mutateInstructions()
    } catch {
      toast.error("Could not delete this instruction")
    } finally {
      setMutatingId(null)
    }
  }

  if (agentLoading && !agent) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner size="lg" />
      </div>
    )
  }

  if (!agent) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
        <Illustration name={agentError ? "moment-error" : "moment-focus-time"} width={160} />
        {agentError ? <WorkSectionErrorCard title="Could not load agent" error={agentError} onRetry={() => void mutateAgent()} /> : null}
        <p className="text-sm text-muted-foreground">This agent doesn&apos;t exist, or you don&apos;t have access to it.</p>
        <Button asChild variant="outline" size="sm">
          <Link href="/agents">
            Back to AI Team
          </Link>
        </Button>
      </div>
    )
  }

  return (
    <>
      <GravitrePageHeader art="spot-knowledge"
        className="px-0 pt-0 sm:px-0 sm:pt-0"
        eyebrow="AI Team"
        title={`What ${agentDisplayName(agent.name)} knows`}
        description="Files, connected apps and instructions this agent can draw on."
        icon={<NavDatabase className="h-5 w-5" />}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="outline" size="sm" className="min-h-11" asChild>
              <Link href="/sources">Manage library</Link>
            </Button>
            <Button type="button" size="sm" className="min-h-11 gap-1.5" onClick={() => setAddOpen(true)}>
              <Icon name="add" size="sm" />
              Add knowledge
            </Button>
          </div>
        }
      />

      {agentError ? <WorkSectionErrorCard title="Could not refresh agent" error={agentError} onRetry={() => void mutateAgent()} /> : null}
      {workspace.assignmentsError || workspace.capabilitiesError || workspace.orgSourcesError ? <WorkSectionErrorCard title="Could not refresh knowledge" error={workspace.assignmentsError || workspace.capabilitiesError || workspace.orgSourcesError} onRetry={() => void workspace.retry()} /> : null}
      <section className="mb-6 grid grid-cols-1 sm:grid-cols-2 gap-[var(--np-kpi-gap)] lg:grid-cols-4">
        <GravitreMetric label="Sources" value={workspace.summary.sourceCount} />
        <GravitreMetric label="Ready to use" value={workspace.summary.indexedLabel} />
        <GravitreMetric
          label="Knowledge health"
          value={workspace.summary.healthLabel}
          className={kpiTone === "emerald" ? "text-success" : undefined}
        />
        <GravitreMetric label="Last updated" value={workspace.summary.lastSyncLabel} />
      </section>

      <div className="relative mb-6 flex w-fit flex-wrap items-center gap-1 rounded-[var(--np-radius-lg)] border border-divide bg-[color:var(--g-surface-2)] p-1">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => selectTab(tab.id)}
            className={cn(
              "relative z-10 min-h-11 rounded-[var(--np-radius-md)] px-4 py-2 text-sm font-medium transition-colors",
              activeTab === tab.id ? "text-foreground" : "text-muted-foreground hover:text-foreground",
            )}
          >
            {activeTab === tab.id ? (
              <motion.span
                layoutId="agent-knowledge-tab"
                className="absolute inset-0 rounded-[var(--np-radius-md)] bg-[color:var(--g-surface-1)] shadow-[var(--np-shadow)]"
                transition={reduced ? { duration: 0 } : { type: "spring", stiffness: 400, damping: 30 }}
              />
            ) : null}
            <span className="relative">{tab.label}</span>
          </button>
        ))}
      </div>

      <AnimatePresence mode="wait">
        <motion.div
          key={activeTab}
          initial={reduced ? false : { opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={reduced ? undefined : { opacity: 0, y: -8 }}
          transition={{ duration: reduced ? 0 : 0.2 }}
        >
          {activeTab === "sources" ? (
            <AgentKnowledgeSourcesTab workspace={workspace} agentId={agentId} agentName={agentDisplayName(agent.name)} />
          ) : null}
          {activeTab === "expert-packs" ? (
            <AgentKnowledgeExpertPacksTab workspace={workspace} agentCapabilities={agent.capabilities} />
          ) : null}
          {activeTab === "instructions" ? (
            <div className="space-y-3">
              {instructionsError ? <WorkSectionErrorCard title="Could not refresh instructions" error={instructionsError} onRetry={() => void mutateInstructions()} /> : null}
              {instructionsLoading ? <p className="text-sm text-muted-foreground">Loading instructions…</p> : !instructionsError && instructions.length === 0 ? (
                <div>
                <Illustration name="moment-welcome" width={130} className="mb-3" />
                <p className="text-sm text-muted-foreground">
                  No custom instructions yet.{" "}
                  <Link href="/training" className="underline underline-offset-2">
                    Add instructions
                  </Link>
                  .
                </p>
                </div>
              ) : (
                instructions.map((instruction) => (
                  <div
                    key={instruction.id}
                    className="flex flex-wrap items-center gap-4 rounded-[var(--np-radius-lg)] border border-divide bg-[color:var(--g-surface-1)] p-4"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <h4 className="font-medium">{instruction.name}</h4>
                        {instruction.is_active ? (
                          <span className={cn("rounded border px-2 py-0.5 text-xs font-medium", STATUS.verified)}>
                            Active
                          </span>
                        ) : null}
                      </div>
                      <p className="mt-1 whitespace-pre-line break-words text-xs text-muted-foreground">{instruction.content}</p>
                    </div>
                    {locked ? null : (
                    <div className="flex flex-wrap gap-2">
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="min-h-11"
                        disabled={Boolean(mutatingId)}
                        onClick={() => void handleToggleInstruction(instruction)}
                      >
                        {instruction.is_active ? "Turn off" : "Turn on"}
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="min-h-11"
                        disabled={Boolean(mutatingId)}
                        onClick={() => {
                          setItemToDelete({ id: instruction.id, name: instruction.name })
                          setDeleteDialogOpen(true)
                        }}
                      >
                        Delete
                      </Button>
                    </div>
                    )}
                  </div>
                ))
              )}
            </div>
          ) : null}
          {activeTab === "retrieval" ? <AgentKnowledgeRetrievalTab agentId={agentId} /> : null}
        </motion.div>
      </AnimatePresence>

      <AgentKnowledgeAddSheet
        open={addOpen}
        onOpenChange={setAddOpen}
        onBrowseExpertPacks={() => selectTab("expert-packs")}
        onBrowseSources={() => selectTab("sources")}
        creatingText={workspace.assigningKey === "text"}
        onCreateText={workspace.createTextKnowledge}
      />

      <AlertDialog open={deleteDialogOpen} onOpenChange={open => { if (!mutatingId) setDeleteDialogOpen(open) }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete instruction?</AlertDialogTitle>
            <AlertDialogDescription>
              “{itemToDelete?.name}” will be deleted for every agent that follows it. You can&apos;t undo this.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={Boolean(mutatingId)}>Cancel</AlertDialogCancel>
            <AlertDialogAction disabled={Boolean(mutatingId)} onClick={event => { event.preventDefault(); void confirmDelete() }}>Delete</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

export default function AgentKnowledgePage({ params }: { params: Promise<{ id: string }> }) {
  const { id: agentId } = use(params)

  return (
    <AppShell title="Knowledge">
      <div className="flex h-full min-h-0 w-full flex-col bg-[color:var(--g-canvas)] px-[var(--np-page-pad-sm)] py-6 sm:px-[var(--np-page-pad)]" data-composition="manage">
        <Suspense fallback={<Spinner size="lg" className="mx-auto mt-20" />}>
          <AgentKnowledgePageBody agentId={agentId} />
        </Suspense>
      </div>
    </AppShell>
  )
}
