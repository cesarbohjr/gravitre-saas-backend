"use client"

import { signInUnproven, SIGN_IN_NOT_CHECKED } from "@/lib/source-inventory"
import { useMemo, useRef, useState } from "react"
import Link from "next/link"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  AssignmentKnowledgeCard,
  AgentKnowledgeCard,
} from "./agent-knowledge-card"
import type { AgentKnowledgeState } from "./use-agent-knowledge"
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
import { agentKnowledgeApi, type AgentKnowledgeAssignment } from "@/lib/api"
import { toast } from "@/components/agents/overlays/toast"
import { Illustration } from "@/components/gravitre/illustration"

export function AgentKnowledgeSourcesTab({
  workspace,
  agentId,
  agentName,
}: {
  workspace: AgentKnowledgeState
  agentId: string
  agentName: string
}) {
  const [query, setQuery] = useState("")
  const [typeFilter, setTypeFilter] = useState("all")
  const [visible, setVisible] = useState(24)
  const [removeTarget, setRemoveTarget] =
    useState<AgentKnowledgeAssignment | null>(null)
  const [removeError, setRemoveError] = useState(false)
  const syncLock = useRef(false)
  const removalLock = useRef(false)
  const [syncingId, setSyncingId] = useState<string | null>(null)

  const assigned = workspace.assignments.filter((a) => a.enabled !== false)

  const filteredAvailable = useMemo(() => {
    const q = query.trim().toLowerCase()
    return workspace.orgSources.filter((s) => {
      if (workspace.assignedSourceIds.has(String(s.id))) return false
      if (typeFilter !== "all" && String(s.type ?? "") !== typeFilter)
        return false
      if (!q) return true
      return String(s.name ?? "")
        .toLowerCase()
        .includes(q)
    })
  }, [workspace.orgSources, workspace.assignedSourceIds, query, typeFilter])

  async function handleSync(assignmentId: string) {
    if (syncLock.current || workspace.assigningKey || workspace.removingId)
      return
    syncLock.current = true
    setSyncingId(assignmentId)
    try {
      const result = await agentKnowledgeApi.syncAssignment(
        agentId,
        assignmentId,
      )
      if (!result.success)
        throw new Error(result.message || "The update didn't start")
      toast.success("Update started")
      await workspace.mutateAssignments()
    } catch {
      toast.error("Could not start the update. Try again.")
    } finally {
      setSyncingId(null)
      syncLock.current = false
    }
  }

  async function remove() {
    if (!removeTarget || removalLock.current) return
    removalLock.current = true
    setRemoveError(false)
    try {
      const removed = await workspace.removeAssignment(removeTarget)
      if (removed) setRemoveTarget(null)
      else setRemoveError(true)
    } finally {
      removalLock.current = false
    }
  }

  return (
    <div className="space-y-8">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end">
        <div className="min-w-0 flex-1 space-y-1.5">
          <label
            htmlFor="kn-search"
            className="text-xs font-medium text-[color:var(--g-text-muted)]"
          >
            Search knowledge
          </label>
          <Input
            id="kn-search"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setVisible(24)
            }}
            placeholder="Search organization knowledge…"
          />
        </div>
        <div className="space-y-1.5">
          <span className="text-xs font-medium text-[color:var(--g-text-muted)]">
            Type
          </span>
          <Select
            value={typeFilter}
            onValueChange={(value) => {
              setTypeFilter(value)
              setVisible(24)
            }}
          >
            <SelectTrigger
              aria-label="Knowledge source type"
              className="min-h-11 w-full sm:w-[160px]"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All types</SelectItem>
              <SelectItem value="file">Files</SelectItem>
              <SelectItem value="url">Web pages</SelectItem>
              <SelectItem value="database">Database</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>

      <section className="space-y-3">
        <h2 className="text-xs font-medium text-[color:var(--g-text-muted)]">
          Assigned to this agent
        </h2>
        {workspace.loading && !assigned.length ? (
          <p className="text-sm text-muted-foreground">
            Loading assigned knowledge…
          </p>
        ) : workspace.assignmentsError && !assigned.length ? (
          <p className="text-sm text-muted-foreground">
            Not available right now. Try again above.
          </p>
        ) : assigned.length === 0 ? (
          <div className="rounded-[var(--np-radius-lg)] border border-dashed border-divide bg-[color:var(--g-surface-2)]/40 px-6 py-10 text-center">
            <Illustration name="moment-welcome" width={160} className="mx-auto mb-4" />
            <p className="text-sm font-medium text-[color:var(--g-text-primary)]">
              Give this agent something to work with.
            </p>
            <p className="mx-auto mt-2 max-w-md text-sm text-[color:var(--g-text-muted)]">
              {agentName} will use what you add to answer and decide.
            </p>
          </div>
        ) : (
          <div className="divide-y border-t border-[color:var(--g-border-default)]">
            {assigned.map((assignment) => (
              <AssignmentKnowledgeCard
                key={
                  assignment.id ??
                  `${assignment.sourceType}-${assignment.sourceId}`
                }
                assignment={assignment}
                ingestion={
                  assignment.sourceType === "rag_source"
                    ? workspace.sourceIngestionById.get(assignment.sourceId)
                    : undefined
                }
                busy={Boolean(
                  workspace.removingId || workspace.assigningKey || syncingId,
                )}
                onRemove={() => {
                  setRemoveError(false)
                  setRemoveTarget(assignment)
                }}
                onSync={
                  assignment.id && !assignment.fromConfig
                    ? () => void handleSync(assignment.id!)
                    : undefined
                }
              />
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-medium text-[color:var(--g-text-muted)]">
            Available to add
          </h2>
          <Button
            className="min-h-11"
            type="button"
            variant="outline"
            size="sm"
            asChild
          >
            <Link href="/sources">Manage library</Link>
          </Button>
        </div>
        {workspace.orgSourcesLoading ? (
          <p className="text-sm text-muted-foreground">
            Loading organization sources…
          </p>
        ) : workspace.orgSourcesError && !workspace.orgSources.length ? (
          <p className="text-sm text-muted-foreground">
            Not available right now. Try again above.
          </p>
        ) : filteredAvailable.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Nothing else matches.{" "}
            <Link href="/sources" className="underline underline-offset-2">
              Add sources in the library
            </Link>
            .
          </p>
        ) : (
          <div className="divide-y border-t border-[color:var(--g-border-default)]">
            {filteredAvailable.slice(0, visible).map((source) => (
              <AgentKnowledgeCard
                key={String(source.id)}
                title={String(source.name ?? "Source")}
                description={String(source.description ?? "")}
                sourceType="rag_source"
                status={signInUnproven(source) ? SIGN_IN_NOT_CHECKED : String(source.status ?? "unknown")}
                meta={String(source.type ?? "")}
                ingestion={workspace.sourceIngestionById.get(String(source.id))}
                detailHref={`/sources/${encodeURIComponent(String(source.id))}/agents`}
                disabled={
                  workspace.loading ||
                  Boolean(
                    workspace.assigningKey || workspace.removingId || syncingId,
                  )
                }
                busy={workspace.assigningKey === `source:${source.id}`}
                onAssign={() =>
                  void workspace.assignOrgSource({
                    id: String(source.id),
                    name: String(source.name ?? "Source"),
                  })
                }
              />
            ))}
          </div>
        )}
        {filteredAvailable.length > visible ? (
          <Button
            className="min-h-11"
            variant="outline"
            onClick={() => setVisible(visible + 24)}
          >
            Show more sources ({filteredAvailable.length - visible} remaining)
          </Button>
        ) : null}
      </section>
      <AlertDialog
        open={Boolean(removeTarget)}
        onOpenChange={(open) => {
          if (!open && !removalLock.current) setRemoveTarget(null)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Remove knowledge from this agent?
            </AlertDialogTitle>
            <AlertDialogDescription>
              {removeTarget?.label} stays in the organization library. This
              removes only its assignment to {agentName}.
            </AlertDialogDescription>
          </AlertDialogHeader>
          {removeError && (
            <p role="alert" className="text-sm text-destructive">
              Could not remove this assignment. Your selection is preserved; try
              again.
            </p>
          )}
          <AlertDialogFooter>
            <AlertDialogCancel className="min-h-11" disabled={Boolean(workspace.removingId)}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              className="min-h-11"
              disabled={Boolean(workspace.removingId)}
              onClick={(event) => {
                event.preventDefault()
                void remove()
              }}
            >
              Remove assignment
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
