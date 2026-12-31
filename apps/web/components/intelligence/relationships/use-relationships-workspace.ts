"use client"

import { useEffect, useMemo, useState } from "react"
import useSWR from "swr"
import { confirmIntelligence } from "@/components/intelligence/overlays/confirm"
import { toast } from "@/components/intelligence/overlays/toast"
import { intelligenceApi, type IntelligenceSnapshot } from "@/lib/api"
import {
  buildEntityLabelMap,
  collectRelationshipTypes,
  countNeedsReview,
  countNewThisWeek,
  entityKey,
  filterAndSortRelationships,
  makeLabelFor,
  readNumber,
} from "@/lib/relationships-graph/utils"
import type { AddNodeMode, RelationshipRow, Selection, SortKey, ViewMode } from "@/lib/relationships-graph/types"

const PAGE_SIZE = 20
const PRIMARY_NODE_TYPES = ["company", "employee", "customer", "vendor", "product"] as const

export function useRelationshipsWorkspace({
  data,
  isLoading,
  enabled,
  viewMode: controlledViewMode,
  onViewModeChange,
}: {
  data: IntelligenceSnapshot | undefined
  isLoading: boolean
  enabled: boolean
  /** When set, the page owns graph/table (Knowledge's Graph / Entities control). */
  viewMode?: ViewMode
  onViewModeChange?: (mode: ViewMode) => void
}) {
  const [query, setQuery] = useState("")
  const [typeFilter, setTypeFilter] = useState("all")
  const [sortKey, setSortKey] = useState<SortKey>("recent")
  const [page, setPage] = useState(0)
  const [showArchived, setShowArchived] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [internalViewMode, setInternalViewMode] = useState<ViewMode>("graph")
  const viewControlled = controlledViewMode !== undefined
  const viewMode = controlledViewMode ?? internalViewMode
  const setViewMode = (mode: ViewMode) => {
    if (onViewModeChange) onViewModeChange(mode)
    if (!viewControlled) setInternalViewMode(mode)
  }
  const [selection, setSelection] = useState<Selection>(null)
  const [addNodeOpen, setAddNodeOpen] = useState(false)
  const [addNodeMode, setAddNodeMode] = useState<AddNodeMode>("entity")
  const [inspectorOpen, setInspectorOpen] = useState(false)
  const [showTestData, setShowTestData] = useState(false)
  const [perspective, setPerspective] = useState("all")
  const [expandedClusters, setExpandedClusters] = useState<Set<string>>(() => new Set())
  const [pinnedIds, setPinnedIds] = useState<Set<string>>(() => new Set())
  const [neighborhoodOn, setNeighborhoodOn] = useState(false)

  useEffect(() => {
    if (viewControlled || typeof window === "undefined") return
    if (window.matchMedia("(max-width: 767px)").matches) {
      setInternalViewMode("table")
    }
  }, [viewControlled])

  useEffect(() => {
    if (selection) setInspectorOpen(true)
    if (selection?.kind !== "node") setNeighborhoodOn(false)
  }, [selection])

  const glossary = (data?.glossary ?? []) as RelationshipRow[]
  const glossaryById = useMemo(
    () => Object.fromEntries(glossary.map((term) => [String(term.id ?? ""), String(term.term ?? "")])),
    [glossary],
  )
  const listKey = enabled
    ? ["admin/intelligence/relationships-list", showArchived ? "archived" : "active"]
    : null
  const {
    data: listData,
    isLoading: listLoading,
    error: listError,
    mutate: mutateList,
  } = useSWR(
    listKey,
    () =>
      intelligenceApi.relationships({
        includeArchived: showArchived,
        limit: 500,
      }),
    {
      // Archived links that can't be read must not take the loaded ones with them: go back to those, and say so.
      onError: () => {
        if (!showArchived || listData) return
        setShowArchived(false)
        toast.error("Could not load archived links")
      },
    },
  )

  const relationships = useMemo(() => {
    const fromApi = (listData?.relationships as RelationshipRow[] | undefined) ?? []
    if (fromApi.length > 0) return fromApi
    return ((data?.entityRelationships ?? []) as RelationshipRow[]).filter((r) =>
      showArchived ? true : !r.archived_at,
    )
  }, [listData, data?.entityRelationships, showArchived])

  const nodesKey = enabled ? ["admin/intelligence/knowledge-nodes"] : null
  const {
    data: nodesData,
    isLoading: nodesLoading,
    error: nodesError,
    mutate: mutateNodes,
  } = useSWR(nodesKey, () => intelligenceApi.knowledgeNodes({ limit: 100 }))

  const graphKey = enabled ? "admin/intelligence/knowledge-graph" : null
  const { data: graphSummary, isLoading: graphSummaryLoading } = useSWR(graphKey, () =>
    intelligenceApi.knowledgeGraph(),
  )

  const nodes = (nodesData?.nodes ?? []) as RelationshipRow[]
  const nodeTypes = nodesData?.primaryNodeTypes?.length
    ? nodesData.primaryNodeTypes
    : [...PRIMARY_NODE_TYPES]

  const entityLabelMap = useMemo(() => buildEntityLabelMap(relationships), [relationships])

  const knowledgeNodeNames = useMemo(
    () =>
      Object.fromEntries(
        nodes.map((n) => [String(n.id ?? ""), String(n.name ?? "")]).filter(([id]) => id),
      ),
    [nodes],
  )

  const labelFor = useMemo(
    () => makeLabelFor(glossaryById, entityLabelMap, knowledgeNodeNames),
    [glossaryById, entityLabelMap, knowledgeNodeNames],
  )

  const relationshipTypes = useMemo(() => collectRelationshipTypes(relationships), [relationships])

  const filtered = useMemo(
    () =>
      filterAndSortRelationships(relationships, {
        query,
        typeFilter,
        sortKey,
        labelFor,
        showTestData,
        perspective,
      }),
    [relationships, query, typeFilter, sortKey, labelFor, showTestData, perspective],
  )

  function openAddNode(mode: AddNodeMode) {
    setAddNodeMode(mode)
    setAddNodeOpen(true)
  }

  function expandCluster(clusterId: string) {
    setExpandedClusters((prev) => new Set(prev).add(clusterId))
  }

  const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const safePage = Math.min(page, pageCount - 1)
  const pageRows = filtered.slice(safePage * PAGE_SIZE, safePage * PAGE_SIZE + PAGE_SIZE)

  const activeRelationships = useMemo(
    () => relationships.filter((rel) => !rel.archived_at),
    [relationships],
  )

  const metrics = useMemo(
    () => ({
      seededNodes: nodes.length,
      learnedRelationships: activeRelationships.length,
      needsReview: countNeedsReview(activeRelationships),
      newThisWeek: countNewThisWeek(activeRelationships),
      avgConfidence: readNumber(graphSummary?.avg_relationship_confidence),
    }),
    [nodes.length, activeRelationships, graphSummary],
  )

  async function setArchived(id: string, archived: boolean) {
    setBusyId(id)
    try {
      const res = await intelligenceApi.setRelationshipArchived(id, archived)
      if (!res?.ok) {
        toast.error(archived ? "Could not archive relationship" : "Could not restore relationship")
        return
      }
      toast.success(archived ? "Relationship archived" : "Relationship restored")
      if (selection?.kind === "edge" && selection.edgeId === id && archived) {
        setSelection(null)
      }
      await mutateList()
    } catch {
      toast.error("Request failed. Try again.")
    } finally {
      setBusyId(null)
    }
  }

  function focusExistingEntity(entityType: string, entityId: string, label?: string) {
    const nodeId = entityId.includes("::") ? entityId : entityKey(entityType, entityId)
    const seeded = nodes.find((n) => String(n.id) === entityId)
    setSelection({
      kind: "node",
      nodeId: seeded ? `seed::${entityId}` : nodeId,
    })
    setInspectorOpen(true)
    setViewMode("graph")
    if (label?.trim()) setQuery(label.trim())
  }

  async function createNode(nodeType: string, nodeName: string): Promise<{ ok: boolean; nodeId?: string }> {
    const name = nodeName.trim()
    if (!name) {
      toast.error("Name is required")
      return { ok: false }
    }
    try {
      const res = await intelligenceApi.createKnowledgeNode({ nodeType, name })
      const nodeId = String(res?.node?.id ?? "")
      toast.success(
        addNodeMode === "first"
          ? "Added. Gravitre will use it as a confirmed fact."
          : "Added",
      )
      await mutateNodes()
      if (nodeId) {
        focusExistingEntity(nodeType, nodeId)
      }
      return { ok: true, nodeId: nodeId || undefined }
    } catch {
      toast.error("Could not add this")
      return { ok: false }
    }
  }

  async function removeNode(id: string) {
    const name = String(nodes.find((n) => String(n.id) === id)?.name ?? "").trim()
    const forget = await confirmIntelligence({
      title: "Forget this fact?",
      description: `Gravitre stops using ${name ? `\u201c${name}\u201d` : "it"} in answers and forecasts. You can add it again later.`,
      confirmLabel: "Forget",
      cancelLabel: "Keep fact",
    })
    if (!forget) return false
    try {
      await intelligenceApi.deleteKnowledgeNode(id)
      toast.success("Removed")
      if (selection?.kind === "node") {
        const nodeId = selection.nodeId
        if (nodeId === `seed::${id}` || nodeId.endsWith(`::${id}`)) {
          setSelection(null)
          setInspectorOpen(false)
        }
      }
      await mutateNodes()
      return true
    } catch {
      toast.error("Could not remove this")
      return false
    }
  }

  async function updateNode(id: string, nodeType: string, nodeName: string) {
    const name = nodeName.trim()
    if (!name) {
      toast.error("Name is required")
      return false
    }
    try {
      await intelligenceApi.updateKnowledgeNode(id, { nodeType, name })
      toast.success("Saved")
      await mutateNodes()
      return true
    } catch {
      toast.error("Could not save this")
      return false
    }
  }

  const loading = isLoading || listLoading

  return {
    // Links or things that never arrived must not read as "none".
    error: (!listData && !showArchived && listError) || (!nodesData && nodesError) || null,
    retry: () => Promise.all([mutateList(), mutateNodes()]),
    glossary,
    glossaryById,
    labelFor,
    relationships,
    filtered,
    pageRows,
    pageCount,
    safePage,
    pageSize: PAGE_SIZE,
    nodes,
    nodeTypes,
    relationshipTypes,
    graphSummary,
    metrics,
    query,
    setQuery,
    typeFilter,
    setTypeFilter,
    sortKey,
    setSortKey,
    page,
    setPage,
    showArchived,
    setShowArchived,
    busyId,
    viewMode,
    setViewMode,
    viewControlled,
    selection,
    setSelection,
    addNodeOpen,
    setAddNodeOpen,
    addNodeMode,
    openAddNode,
    inspectorOpen,
    setInspectorOpen,
    showTestData,
    setShowTestData,
    perspective,
    setPerspective,
    expandedClusters,
    expandCluster,
    loading,
    nodesLoading,
    graphSummaryLoading,
    enabled,
    setArchived,
    createNode,
    focusExistingEntity,
    removeNode,
    updateNode,
    pinnedIds,
    neighborhoodOn,
    setNeighborhoodOn,
    togglePin: (nodeId: string) => {
      setPinnedIds((prev) => {
        const next = new Set(prev)
        if (next.has(nodeId)) next.delete(nodeId)
        else next.add(nodeId)
        return next
      })
    },
    clearPins: () => setPinnedIds(new Set()),
  }
}

export type RelationshipsWorkspaceState = ReturnType<typeof useRelationshipsWorkspace>
