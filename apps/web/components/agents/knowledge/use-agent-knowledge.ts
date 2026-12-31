"use client"

import { signInUnproven, SIGN_IN_NOT_CHECKED } from "@/lib/source-inventory"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import useSWR from "swr"
import { toast } from "@/components/agents/overlays/toast"
import {
  agentKnowledgeApi,
  ragAdminApi,
  sourcesApi,
  type AgentKnowledgeAssignment,
} from "@/lib/api"
import { freshnessLabelText } from "@/lib/intelligence/visibility-helpers"
import type { SourceSyncHistoryItem } from "@/types/api"
import type { SourceIngestionSnapshot } from "./source-ingestion-indicator"
import {
  buildOrgSourceAssignmentPayload,
  buildPackAssignmentPayload,
  formatKnowledgeAssignError,
  formatKnowledgeRemoveError,
  type PackAssignInput,
} from "@/lib/agent-knowledge-assign"

export type AgentKnowledgeTab =
  | "sources"
  | "expert-packs"
  | "instructions"
  | "retrieval"

export function useAgentKnowledge(
  agentId: string,
  agentName: string,
  agentDepartment?: string | null,
) {
  const mutationLock = useRef(false)
  const [assigningKey, setAssigningKey] = useState<string | null>(null)
  const [removingId, setRemovingId] = useState<string | null>(null)

  const {
    data: assignmentData,
    isLoading: assignmentsLoading,
    error: assignmentsError,
    mutate: mutateAssignments,
  } = useSWR(agentId ? `agent/${agentId}/knowledge-assignments` : null, () =>
    agentKnowledgeApi.listAssignments(agentId),
  )

  const {
    data: capabilities,
    isLoading: capabilitiesLoading,
    error: capabilitiesError,
    mutate: mutateCapabilities,
  } = useSWR(agentId ? `agent/${agentId}/capabilities` : null, () =>
    agentKnowledgeApi.getCapabilities(agentId),
  )

  const assignments = useMemo(
    () => assignmentData?.assignments ?? [],
    [assignmentData?.assignments],
  )

  const {
    data: orgSourcesData,
    isLoading: orgSourcesLoading,
    error: orgSourcesError,
    mutate: mutateOrgSources,
  } = useSWR("org-rag-sources", () => sourcesApi.list())

  const orgSources = useMemo(
    () => orgSourcesData?.sources ?? [],
    [orgSourcesData?.sources],
  )

  const syncingSourceIds = useMemo(
    () =>
      orgSources
        .filter((source) => {
          const status = String(source.status ?? "").toLowerCase()
          return status === "syncing" || status === "processing"
        })
        .map((source) => String(source.id ?? ""))
        .filter(Boolean),
    [orgSources],
  )

  useSWR(
    syncingSourceIds.length > 0 ? "org-rag-sources-sync-poll" : null,
    () => sourcesApi.list(),
    {
      refreshInterval: 5000,
      onSuccess: () => {
        void mutateOrgSources()
      },
    },
  )

  const [syncHistoryById, setSyncHistoryById] = useState<
    Map<string, SourceSyncHistoryItem[]>
  >(new Map())

  useEffect(() => {
    if (syncingSourceIds.length === 0) {
      setSyncHistoryById(new Map())
      return
    }

    let cancelled = false

    async function pollSyncHistory() {
      const entries = await Promise.all(
        syncingSourceIds.map(async (sourceId) => {
          try {
            const { history } = await sourcesApi.getSyncHistory(sourceId)
            return [sourceId, history] as const
          } catch {
            return [sourceId, []] as const
          }
        }),
      )
      if (cancelled) return
      setSyncHistoryById(
        new Map(entries as Array<[string, SourceSyncHistoryItem[]]>),
      )
      await mutateOrgSources()
    }

    void pollSyncHistory()
    const timer = window.setInterval(() => void pollSyncHistory(), 5000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [mutateOrgSources, syncingSourceIds])

  const sourceIngestionById = useMemo(() => {
    const map = new Map<string, SourceIngestionSnapshot>()
    for (const source of orgSources) {
      const id = String(source.id ?? "")
      if (!id) continue
      const history = syncHistoryById.get(id) ?? []
      const latest = history[0]
      const status = String(source.status ?? "").toLowerCase()
      const historyRunning =
        String(latest?.status ?? "").toLowerCase() === "running"
      const indexing =
        status === "syncing" || status === "processing" || historyRunning
      map.set(id, {
        status: indexing ? "syncing" : signInUnproven(source) ? SIGN_IN_NOT_CHECKED : String(source.status ?? ""),
        documentCount:
          typeof source.document_count === "number"
            ? source.document_count
            : undefined,
        lastSyncAt:
          source.last_sync_at ?? source.updated_at ?? latest?.createdAt ?? null,
        syncProgress: null,
      })
    }
    return map
  }, [orgSources, syncHistoryById])

  const assignedPackIds = useMemo(
    () =>
      new Set(
        assignments
          .filter((a) => a.sourceType === "knowledge_pack")
          .map((a) => a.sourceId),
      ),
    [assignments],
  )

  const assignedSourceIds = useMemo(
    () =>
      new Set(
        assignments
          .filter((a) => a.sourceType === "rag_source")
          .map((a) => a.sourceId),
      ),
    [assignments],
  )

  const lastSyncedAt = useMemo(() => {
    const times = assignments
      .map((a) => a.lastSyncedAt)
      .filter(Boolean)
      .map((t) => new Date(String(t)).getTime())
      .filter((n) => !Number.isNaN(n))
    if (times.length === 0) return null
    return new Date(Math.max(...times)).toISOString()
  }, [assignments])

  const summary = useMemo(
    () => ({
      sourceCount: assignmentData
        ? assignments.filter((a) => a.enabled !== false).length
        : "Not available",
      indexedLabel:
        capabilities?.connectedKnowledgeSources?.length != null
          ? String(capabilities.connectedKnowledgeSources.length)
          : "Not available",
      healthLabel: capabilities?.freshnessStatus ? freshnessLabelText(capabilities.freshnessStatus) : "Not available",
      lastSyncLabel: lastSyncedAt
        ? new Date(lastSyncedAt).toLocaleString(undefined, {
            month: "short",
            day: "numeric",
            hour: "numeric",
            minute: "2-digit",
          })
        : "—",
    }),
    [assignmentData, assignments, capabilities, lastSyncedAt],
  )

  const assignPack = useCallback(
    async (pack: PackAssignInput) => {
      const key = `pack:${pack.id}`
      if (assignedPackIds.has(pack.id)) {
        toast.info(`${pack.name} is already assigned`)
        return true
      }
      if (mutationLock.current) return false
      mutationLock.current = true
      setAssigningKey(key)
      try {
        await agentKnowledgeApi.createAssignment(
          agentId,
          buildPackAssignmentPayload(pack),
        )
        toast.success(`${pack.name} assigned to ${agentName}`)
        await Promise.allSettled([mutateAssignments(), mutateCapabilities()])
        return true
      } catch (error) {
        console.error("[agent-knowledge] assign pack failed:", error)
        toast.error(formatKnowledgeAssignError(error, pack.name))
        return false
      } finally {
        setAssigningKey(null)
        mutationLock.current = false
      }
    },
    [
      agentId,
      agentName,
      assignedPackIds,
      mutateAssignments,
      mutateCapabilities,
    ],
  )

  const assignOrgSource = useCallback(
    async (source: { id: string; name: string }) => {
      const key = `source:${source.id}`
      if (assignedSourceIds.has(source.id)) {
        toast.info(`${source.name} is already assigned`)
        return true
      }
      if (mutationLock.current) return false
      mutationLock.current = true
      setAssigningKey(key)
      try {
        await agentKnowledgeApi.createAssignment(
          agentId,
          buildOrgSourceAssignmentPayload(source),
        )
        toast.success(`${source.name} assigned to ${agentName}`)
        await Promise.allSettled([mutateAssignments(), mutateCapabilities()])
        return true
      } catch (error) {
        console.error("[agent-knowledge] assign source failed:", error)
        toast.error(formatKnowledgeAssignError(error, source.name))
        return false
      } finally {
        setAssigningKey(null)
        mutationLock.current = false
      }
    },
    [
      agentId,
      agentName,
      assignedSourceIds,
      mutateAssignments,
      mutateCapabilities,
    ],
  )

  const removeAssignment = useCallback(
    async (assignment: AgentKnowledgeAssignment) => {
      if (!assignment.id || assignment.fromConfig) {
        toast.error(
          "Assign this source again first, then remove it.",
        )
        return false
      }
      if (mutationLock.current) return false
      mutationLock.current = true
      setRemovingId(assignment.id)
      try {
        await agentKnowledgeApi.deleteAssignment(agentId, assignment.id)
        toast.success(`${assignment.label} removed from this agent`)
        await Promise.allSettled([mutateAssignments(), mutateCapabilities()])
        return true
      } catch (error) {
        console.error("[agent-knowledge] remove failed:", error)
        toast.error(formatKnowledgeRemoveError(error, assignment.label))
        return false
      } finally {
        setRemovingId(null)
        mutationLock.current = false
      }
    },
    [agentId, mutateAssignments, mutateCapabilities],
  )

  const createTextKnowledge = useCallback(
    async (input: { title: string; text: string }) => {
      const title = input.title.trim()
      const text = input.text.trim()
      if (!title || !text) {
        toast.error("Enter a title and the knowledge text before saving.")
        return false
      }
      if (mutationLock.current) return false
      mutationLock.current = true
      setAssigningKey("text")
      try {
        const source = await ragAdminApi.createSource({
          title,
          type: "manual",
          agent_id: agentId,
          metadata: { origin: "native_text" },
        })
        if (!source.id) {
          throw new Error("Gravitre couldn't confirm the text was saved.")
        }
        const ingest = await ragAdminApi.ingestText({
          sourceId: source.id,
          title,
          text,
        })
        if (!ingest.ingest_id) {
          throw new Error("The text was saved, but Gravitre couldn't start reading it.")
        }
        await agentKnowledgeApi.createAssignment(
          agentId,
          buildOrgSourceAssignmentPayload({ id: source.id, name: title }),
        )
        toast.success(
          `${title} added to ${agentName}. It can be used once Gravitre has finished reading it.`,
        )
        await Promise.allSettled([
          mutateAssignments(),
          mutateCapabilities(),
          mutateOrgSources(),
        ])
        return true
      } catch (error) {
        toast.error(formatKnowledgeAssignError(error, title || "Text knowledge"))
        return false
      } finally {
        setAssigningKey(null)
        mutationLock.current = false
      }
    },
    [
      agentId,
      agentName,
      mutateAssignments,
      mutateCapabilities,
      mutateOrgSources,
    ],
  )

  return {
    assignments,
    assignmentsError,
    capabilitiesError,
    orgSourcesError,
    retry: () =>
      Promise.all([
        mutateAssignments(),
        mutateCapabilities(),
        mutateOrgSources(),
      ]),
    orgSources,
    capabilities,
    summary,
    assignedPackIds,
    assignedSourceIds,
    assigningKey,
    removingId,
    loading: assignmentsLoading || capabilitiesLoading,
    orgSourcesLoading,
    agentDepartment,
    assignPack,
    assignOrgSource,
    createTextKnowledge,
    removeAssignment,
    mutateAssignments,
    sourceIngestionById,
  }
}

export type AgentKnowledgeState = ReturnType<typeof useAgentKnowledge>
