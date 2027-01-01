import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
/**
 * Typed API client for FastAPI backend
 * All methods include auth headers automatically via fetcher
 */

import { extractApiErrorMessage } from "@/lib/api-error-message"
import { apiFetch, fetcher } from "@/lib/fetcher"
import { requestAgentInterrupt } from "@/lib/agent-interrupts"
import type {
  AgentImprovementState,
  AgentImprovementsRequest,
  AgentImprovementsResult,
} from "@/lib/intelligence/agent-improvements"
import type {
  User,
  UserProfile,
  Organization,
  OperatorSummary,
  OperatorDetail,
  OperatorListResponse,
  OperatorSessionSummary,
  OperatorSessionDetail,
  OperatorSessionListResponse,
  OperatorSessionCreateRequest,
  OperatorActionPlanRequest,
  Agent,
  AgentMemory,
  AgentListResponse,
  CreateAgentRequest,
  Workflow,
  WorkflowListResponse,
  WorkflowNode,
  WorkflowEdge,
  WorkflowSchedule,
  ScheduledItem,
  SchedulesListParams,
  SchedulesListResponse,
  CreateWorkflowRequest,
  UpdateWorkflowRequest,
  Run,
  RunDetailResponse,
  RunListResponse,
  ExecuteWorkflowRequest,
  ExecuteWorkflowResponse,
  WorkflowDryRunResponse,
  ApproveRejectRequest,
  Connector,
  ConnectorListResponse,
  CreateConnectorRequest,
  CreateFederationHandoffRequest,
  CreateFederationConnectorGrantRequest,
  CreateFederationDelegatedTaskRequest,
  Source,
  SourceListResponse,
  CreateSourceRequest,
  DataSourceTypesResponse,
  DataSourceTestResponse,
  DataSourceQueryResponse,
  SourceSyncHistoryItem,
  SourceConnectorOption,
  SourceDetail,
  SearchResponse,
  SearchHistoryItem,
  Conversation,
  ConversationMessage,
  TrainingDatasetType,
  TrainingDataset,
  TrainingJob,
  CustomInstruction,
  CustomInstructionKind,
  TrainingDatasetListResponse,
  TrainingJobListResponse,
  CustomInstructionListResponse,
  FineTunedModelListResponse,
  WorkflowAgentListResponse,
  AgentFineTunedModelAssignment,
  AuditLog,
  AuditListResponse,
  AuditSummary,
  Subscription,
  Invoice,
  BillingOverview,
  ApiKey,
  ApiKeyListResponse,
  BillingUsageResponse,
  LiteSeatsResponse,
  MesonAddonsResponse,
  NotificationListResponse,
  OnboardingProgress,
  LiteTask,
  LiteDeliverable,
  LiteResultsSummary,
  SSOConfiguration,
  SSOConfigurationCreate,
  SSOInitResponse,
  SignInDomain,
  MetricsOverview,
  MetricInsight,
  MarketplaceRegistryConnector,
  MarketplaceBillingStatus,
  MarketplaceAssetPayoutSummary,
  MarketplacePublisherPayoutSyncResult,
  MarketplacePublisherRevenueAnalytics,
  MarketplacePartnerPricing,
  MarketplaceAnalyticsSummary,
  MarketplaceAssetCheckoutResult,
  MarketplaceAssetEntitlementStatus,
  MarketplaceCategoriesResponse,
  MarketplaceFederatedConnectorSummary,
  MarketplaceRoiSummary,
  MarketplaceReviewsResponse,
  MarketplaceSavesListResponse,
  MarketplaceAssetCloneResult,
  MarketplaceAssetDetail,
  MarketplaceAssetInstallCheck,
  MarketplaceAssetInstallResult,
  MarketplaceAssetsListResponse,
  MarketplacePublisherProfile,
  MarketplaceInstallBlocker,
  MarketplaceInstallsListResponse,
  FederationPartnership,
  FederationHandoff,
  FederationConnectorGrant,
  FederationDelegatedTask,
  AgentInterrupt,
  AgentInterruptRequest,
  MarketplaceSandboxDemoResult,
  MarketplaceSandboxProvisionResult,
  MarketplaceSandboxStatus,
  PartnerConnectorSubmission,
  PartnerSecurityChecklist,
  EnterpriseDataRegion,
  EnterpriseBranding,
  EnterpriseDomainInstructions,
  EnterpriseDomainVerifyResult,
  EnterpriseWorkforceAnalytics,
  EnterpriseCostAttribution,
  AgentRoiReport,
  EnterpriseSiemConfig,
  EnterpriseSiemEventType,
  EnterpriseSiemTestResult,
  PrivateConnectorBundle,
  IntegrationHealthScore,
  IntegrationHealthSnapshot,
  IntegrationHealthHistoryResponse,
  IntegrationSuggestion,
  IntegrationSuggestionsResponse,
  IntegrationSuggestionScanResponse,
  IntegrationSuggestionApplyResponse,
  PlatformCsWorkspaceResponse,
  PlatformCsAlertsResponse,
  PlatformCsEscalateResponse,
  PlatformCsSnapshotBackfillResponse,
  PlatformCsTenantQueueActionResponse,
  WorkflowFailureAlert,
  WorkflowFailureAlertsResponse,
  WorkflowFailurePredictionScanResponse,
  OrgFailurePredictionScanResponse,
  KnowledgeSyncJob,
  KnowledgeSyncJobsResponse,
  KnowledgeSyncTriggerResponse,
  WorkflowDigitalTwinResponse,
  ResumeGraphRunRequest,
  ApprovalBatchView,
  ApprovalBatchDecideRequest,
  RunCompensationSummary,
  AutonomousRunBudgetLimits,
  AutonomousRunBudgetUsage,
  EnterpriseAutonomousRunBudgets,
  EnterpriseHipaaStatus,
  EnterpriseTransparencyLogsResponse,
  EnterpriseTransparencyExport,
  AgentSwarmRun,
  AgentSwarmListResponse,
  AgentSwarmStartRequest,
  MlModelDetail,
  MlModelListResponse,
  MlModelSummary,
  CreateMlModelRequest,
  MlModelType,
  MlPredictRequest,
  MlPredictResponse,
} from "@/types/api"

// Base URL for backend API (can be overridden via env).
// Paths passed to apiUrl() always start with /api/… — when NEXT_PUBLIC_API_URL ends
// with /api, strip the duplicate segment so production does not hit /api/api/….
const API_BASE = process.env.NEXT_PUBLIC_API_URL || ""

if (typeof window !== "undefined") {
  const base = API_BASE.trim().replace(/\/+$/, "")
  if (
    base &&
    !base.startsWith("/") &&
    !base.startsWith(window.location.origin)
  ) {
    console.warn(
      "[Gravitre] NEXT_PUBLIC_API_URL bypasses the Next.js BFF. Leave it unset so /api/* routes proxy through the web app with auth and org headers.",
    )
  }
}

function apiUrl(path: string): string {
  const base = API_BASE.trim().replace(/\/+$/, "")
  if (!base) return path
  if (path.startsWith("/api/") && base.endsWith("/api")) {
    return `${base}${path.slice(4)}`
  }
  return `${base}${path}`
}

function extractErrorMessage(payload: unknown): string | null {
  return extractApiErrorMessage(payload)
}

export { extractApiErrorMessage }

export class ApiRequestError extends Error {
  status: number
  payload: unknown

  constructor(message: string, status: number, payload: unknown) {
    super(message)
    this.name = "ApiRequestError"
    this.status = status
    this.payload = payload
  }
}

function unwrapAgent(payload: unknown): Agent {
  if (payload && typeof payload === "object" && "agent" in payload) {
    return (payload as { agent: Agent }).agent
  }
  return payload as Agent
}

async function postJson<T>(url: string, data: unknown, workspaceScope?: RequestWorkspaceScope): Promise<T> {
  const response = await apiFetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    workspaceScope,
  })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new ApiRequestError(
      extractErrorMessage(error) || `Request failed: ${response.status}`,
      response.status,
      error,
    )
  }
  return response.json()
}

async function postForm<T>(url: string, data: FormData): Promise<T> {
  const response = await apiFetch(url, {
    method: "POST",
    body: data,
  })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new ApiRequestError(
      extractErrorMessage(error) || `Request failed: ${response.status}`,
      response.status,
      error,
    )
  }
  return response.json()
}

async function patchJson<T>(url: string, data: unknown): Promise<T> {
  const response = await apiFetch(url, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new ApiRequestError(
      extractErrorMessage(error) || `Request failed: ${response.status}`,
      response.status,
      error,
    )
  }
  return response.json()
}

async function deleteJson<T>(url: string): Promise<T> {
  const response = await apiFetch(url, { method: "DELETE" })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new ApiRequestError(extractErrorMessage(error) || `Request failed: ${response.status}`, response.status, error)
  }
  return response.json()
}

async function putJson<T>(url: string, data: unknown): Promise<T> {
  const response = await apiFetch(url, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new ApiRequestError(extractErrorMessage(error) || `Request failed: ${response.status}`, response.status, error)
  }
  return response.json()
}

async function deleteRequest(url: string): Promise<void> {
  const response = await apiFetch(url, { method: "DELETE" })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new ApiRequestError(extractErrorMessage(error) || `Request failed: ${response.status}`, response.status, error)
  }
}

async function postNoContent(url: string, data?: unknown): Promise<void> {
  const response = await apiFetch(url, {
    method: "POST",
    headers: data ? { "Content-Type": "application/json" } : undefined,
    body: data ? JSON.stringify(data) : undefined,
  })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new ApiRequestError(extractErrorMessage(error) || `Request failed: ${response.status}`, response.status, error)
  }
}

// ============ Auth ============
export const authApi = {
  me: () => fetcher<UserProfile>(apiUrl("/api/auth/me")),
  updateProfile: (data: Partial<User>) => patchJson<User>(apiUrl("/api/auth/me"), data),
  changePassword: (currentPassword: string, newPassword: string) =>
    postJson<void>(apiUrl("/api/auth/change-password"), {
      current_password: currentPassword,
      new_password: newPassword,
    }),
  listSessions: () =>
    fetcher<{
      sessions: { id: string; device: string; ip: string; last_active: string; current: boolean }[]
    }>(apiUrl("/api/auth/sessions")),
  revokeSession: (sessionId: string) => deleteRequest(apiUrl(`/api/auth/sessions/${sessionId}`)),
  revokeAllSessions: () => postJson<void>(apiUrl("/api/auth/sessions/revoke-all"), {}),
  uploadAvatar: async (file: File) => {
    const formData = new FormData()
    formData.append("avatar", file)
    const response = await apiFetch(apiUrl("/api/auth/avatar"), {
      method: "POST",
      body: formData,
    })
    if (!response.ok) {
      const error = await response.json().catch(() => ({}))
      throw new Error(extractErrorMessage(error) || `Upload failed: ${response.status}`)
    }
    return response.json() as Promise<{ avatar_url: string }>
  },
  removeAvatar: () => deleteRequest(apiUrl("/api/auth/avatar")),
}

// ============ Operators ============
export const operatorsApi = {
  list: () => fetcher<OperatorListResponse>(apiUrl("/api/operators")),
  get: (id: string) => fetcher<OperatorDetail>(apiUrl(`/api/operators/${id}`)),
  create: (data: { name: string; description?: string }) =>
    postJson<OperatorDetail>(apiUrl("/api/operators"), data),
  update: (id: string, data: Partial<OperatorSummary>) =>
    patchJson<OperatorDetail>(apiUrl(`/api/operators/${id}`), data),
  delete: (id: string) => deleteRequest(apiUrl(`/api/operators/${id}`)),
  
  // Sessions
  listSessions: (operatorId: string) =>
    fetcher<OperatorSessionListResponse>(apiUrl(`/api/operators/${operatorId}/sessions`)),
  getSession: (operatorId: string, sessionId: string) =>
    fetcher<OperatorSessionDetail>(apiUrl(`/api/operators/${operatorId}/sessions/${sessionId}`)),
  createSession: (operatorId: string, data: OperatorSessionCreateRequest) =>
    postJson<OperatorSessionSummary>(apiUrl(`/api/operators/${operatorId}/sessions`), data),
  
  // AI Planning
  createPlan: (operatorId: string, data: OperatorActionPlanRequest) =>
    postJson<{ plan_id: string; title: string; summary: string; steps: unknown[] }>(
      apiUrl(`/api/operators/${operatorId}/plan`),
      data
    ),
  executePlan: (operatorId: string, data: { session_id: string; plan_id: string; step_id: string }) =>
    postJson<{ action_id: string; status: string }>(apiUrl(`/api/operators/${operatorId}/run`), data),
}

// ============ Agents ============
export const agentsApi = {
  list: () => fetcher<AgentListResponse>(apiUrl("/api/agents")),
  get: async (id: string) => unwrapAgent(await fetcher<unknown>(apiUrl(`/api/agents/${id}`))),
  create: async (data: CreateAgentRequest) => unwrapAgent(await postJson<unknown>(apiUrl("/api/agents"), data)),
  update: async (id: string, data: Partial<Agent>) =>
    unwrapAgent(await patchJson<unknown>(apiUrl(`/api/agents/${id}`), data)),
  uploadAvatar: async (id: string, file: File) => {
    const formData = new FormData()
    formData.append("avatar", file)
    const response = await apiFetch(apiUrl(`/api/agents/${id}/avatar`), {
      method: "POST",
      body: formData,
    })
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}))
      throw new Error(
        typeof (payload as { error?: unknown }).error === "string"
          ? String((payload as { error: string }).error)
          : "Upload failed",
      )
    }
    return response.json() as Promise<{ avatarUrl: string | null; agent?: Agent }>
  },
  removeAvatar: (id: string) => deleteRequest(apiUrl(`/api/agents/${id}/avatar`)),
  delete: (id: string) => deleteRequest(apiUrl(`/api/agents/${id}`)),
  start: async (id: string) => unwrapAgent(await postJson<unknown>(apiUrl(`/api/agents/${id}/start`), {})),
  stop: async (id: string) => unwrapAgent(await postJson<unknown>(apiUrl(`/api/agents/${id}/stop`), {})),
  listMemories: (agentId: string, params?: { category?: string; q?: string }) => {
    const search = new URLSearchParams()
    if (params?.category) search.set("category", params.category)
    if (params?.q) search.set("q", params.q)
    const query = search.toString()
    return fetcher<AgentMemory[]>(
      apiUrl(`/api/agents/${agentId}/memories${query ? `?${query}` : ""}`)
    )
  },
  createMemory: (agentId: string, data: Partial<AgentMemory> & { content: string }) =>
    postJson<AgentMemory>(apiUrl(`/api/agents/${agentId}/memories`), data),
  updateMemory: (agentId: string, memoryId: string, data: Partial<AgentMemory>) =>
    patchJson<AgentMemory>(apiUrl(`/api/agents/${agentId}/memories/${memoryId}`), data),
  deleteMemory: (agentId: string, memoryId: string) =>
    deleteRequest(apiUrl(`/api/agents/${agentId}/memories/${memoryId}`)),
  searchMemories: (agentId: string, data: { query: string; topK?: number; category?: string }) =>
    postJson<AgentMemory[]>(apiUrl(`/api/agents/${agentId}/memories/search`), data),
}

export interface AgentIdentityRecord {
  id?: string
  orgId?: string
  agentId?: string
  departmentId?: string | null
  agentRole?: string
  trustLevel?: string
  allowedToolPatterns?: string[]
  allowedActionKinds?: string[]
  allowedDataScopes?: string[]
  maxActionsPerDay?: number | null
  maxTokensPerDay?: number | null
  maxSpendUsdPerDay?: number | null
  canDelegate?: boolean
  approvalRuleOverrides?: Record<string, string>
  updatedAt?: string
}

export interface AgentIdentityStatus {
  identity: AgentIdentityRecord | null
  effective?: {
    trustLevel?: string | null
    allowedToolPatterns?: string[]
    allowedActionKinds?: string[]
    activeDelegationId?: string | null
  }
  usageToday?: { actions: number; tokens: number; spendUsd: number }
  usageDate?: string
}

export const agentIdentityApi = {
  get: (agentId: string) => fetcher<AgentIdentityStatus>(apiUrl(`/api/agents/${agentId}/identity`)),
  upsert: (agentId: string, data: Partial<AgentIdentityRecord>) =>
    putJson<{ identity: AgentIdentityRecord }>(apiUrl(`/api/agents/${agentId}/identity`), data),
  listDelegations: (agentId: string) =>
    fetcher<{ grants: Array<Record<string, unknown>> }>(apiUrl(`/api/agents/${agentId}/delegations`)),
  createDelegation: (
    agentId: string,
    data: {
      grantorAgentId?: string
      granteeAgentId?: string
      granteeUserId?: string
      delegatedPermissions?: Record<string, unknown>
      reason?: string
      expiresInMinutes?: number
    },
  ) =>
    postJson<{ grant: Record<string, unknown> }>(
      apiUrl(`/api/agents/${agentId}/delegations`),
      data,
    ),
  revokeDelegation: (agentId: string, grantId: string) =>
    deleteJson<{ grant: Record<string, unknown> }>(
      apiUrl(`/api/agents/${agentId}/delegations/${grantId}`),
    ),
}

export interface AgentKnowledgeAssignment {
  id?: string
  agentId?: string
  sourceType: string
  sourceId: string
  label: string
  includeRules?: string[]
  excludeRules?: string[]
  syncFrequency?: string
  syncEnabled?: boolean
  freshnessStatus?: string
  lastSyncedAt?: string | null
  enabled?: boolean
  fromConfig?: boolean
}

export interface AgentCapabilityProfile {
  connectorProfile?: import("@/types/api").AgentConnectorProfile
  agentId: string
  capabilities?: string[]
  allowedConnectors?: string[]
  canExecuteWithApproval?: boolean
  connectedKnowledgeSources: Array<{ label?: string; sourceType?: string; freshnessStatus?: string }>
  availableReadActions: string[]
  availableWriteActions: string[]
  approvalRequiredActions: string[]
  learningSources: string[]
  memoryCount: number
  freshnessStatus: string
  confidenceScore: number
}

/** Model Studio "Improve agent": apply selected improvements and read back what landed. */
export const agentImprovementsApi = {
  getState: (agentId: string) =>
    fetcher<AgentImprovementState>(apiUrl(`/api/agents/${encodeURIComponent(agentId)}/improvements`)),
  apply: (agentId: string, body: AgentImprovementsRequest) =>
    postJson<AgentImprovementsResult>(apiUrl(`/api/agents/${encodeURIComponent(agentId)}/improvements`), body),
}

export const agentKnowledgeApi = {
  listAssignments: (agentId: string) =>
    fetcher<{ assignments: AgentKnowledgeAssignment[] }>(
      apiUrl(`/api/agents/${agentId}/knowledge-assignments`)
    ),
  createAssignment: (agentId: string, data: Partial<AgentKnowledgeAssignment> & { sourceType: string; sourceId: string; label: string }) =>
    postJson<AgentKnowledgeAssignment>(apiUrl(`/api/agents/${agentId}/knowledge-assignments`), data),
  updateAssignment: (agentId: string, assignmentId: string, data: Partial<AgentKnowledgeAssignment>) =>
    patchJson<AgentKnowledgeAssignment>(
      apiUrl(`/api/agents/${agentId}/knowledge-assignments/${assignmentId}`),
      data
    ),
  deleteAssignment: (agentId: string, assignmentId: string) =>
    deleteRequest(apiUrl(`/api/agents/${agentId}/knowledge-assignments/${assignmentId}`)),
  syncAssignment: (agentId: string, assignmentId: string) =>
    postJson<{ success: boolean; message?: string }>(
      apiUrl(`/api/agents/${agentId}/knowledge-assignments/${assignmentId}/sync`),
      {}
    ),
  getCapabilities: (agentId: string) =>
    fetcher<AgentCapabilityProfile>(apiUrl(`/api/agents/${agentId}/capabilities`)),
  getMemoryLineage: (agentId: string) =>
    fetcher<{ lineage: Array<Record<string, unknown>> }>(apiUrl(`/api/agents/${agentId}/memory-lineage`)),
  testRetrieval: (agentId: string, query: string) =>
    postJson<{
      query: string
      matchCount: number
      sources: Array<Record<string, unknown>>
      missingAssignments?: string[]
      usedAssignedOnly?: boolean
    }>(apiUrl(`/api/agents/${agentId}/knowledge-assignments/test-retrieval`), { query }),
  listDemoWorkflows: () =>
    fetcher<{ workflows: Array<Record<string, unknown>> }>(apiUrl("/api/agents/demo-knowledge-workflows")),
}

// ============ Meson ============
export interface MesonInterpretResponse {
  intent: string
  department: string
  systems: string[]
  outputTypes: string[]
  generatedConfig: {
    agent: string
    agent_role?: string
    agent_description?: string
    training: string[]
    workflows: string[]
    sample_outputs: string[]
  }
  confidence?: number
  explanation?: string
}

export interface MesonDeployResponse {
  agentId: string
  workflowId?: string | null
  result: MesonInterpretResponse
}

export interface MesonSuggestion {
  id: string
  nodeType: string
  label: string
  reason?: string
  confidence?: number
  /** Module C / STA-331: true when score is heuristic, not feedback/outcome-derived. */
  confidenceIsEstimate?: boolean
  confidenceSource?: string
}

export interface MesonSuggestionsResponse {
  suggestions: MesonSuggestion[]
}

export interface MesonAlert {
  id: string
  severity: "info" | "warning" | "critical" | string
  title: string
  message: string
  autoFixable?: boolean
  actionType?: "navigate" | string
  actionTarget?: string
  fixLabel?: string
}

export interface MesonAlertsResponse {
  alerts: MesonAlert[]
}

export interface MesonInsight {
  id: string
  title: string
  summary: string
  category?: string
}

export interface MesonInsightsResponse {
  insights: MesonInsight[]
}

export interface MesonPageContextResponse {
  insights: MesonInsight[]
  suggestions: MesonSuggestion[]
  source?: string | null
}

export interface MesonFeedbackRequest {
  suggestionId: string
  action: "accepted" | "dismissed"
  reason?: string
  workflowId?: string
}

export interface MesonPreferencesResponse {
  department?: string | null
  systems?: string[]
  outputTypes?: string[]
  preferredBuildHoursUtc?: number[]
  interpretCount?: number
  deployCount?: number
}

export interface MesonFeedbackMetricsResponse {
  acceptedCount?: number
  dismissedCount?: number
  acceptanceRate?: number | null
  suggestions?: Array<{
    suggestionId: string
    accepted: number
    dismissed: number
    acceptanceRate?: number | null
  }>
}

export const mesonApi = {
  interpret: (data: {
    intent: string
    department: string
    systems: string[]
    outputTypes: string[]
  }) => postJson<MesonInterpretResponse>(apiUrl("/api/meson/interpret"), data),
  deploy: (data: {
    intent: string
    department: string
    systems: string[]
    outputTypes: string[]
    generatedConfig?: MesonInterpretResponse["generatedConfig"]
    createWorkflow?: boolean
    icon?: string
    avatarColor?: string
  }) => postJson<MesonDeployResponse>(apiUrl("/api/meson/deploy"), data),
  suggestions: (data: {
    workflowState?: Record<string, unknown>
    lastAddedNode?: Record<string, unknown>
    workflowId?: string
  }) =>
    postJson<MesonSuggestionsResponse>(apiUrl("/api/meson/suggestions"), data),
  alerts: (params?: { workflowId?: string; vendors?: string[] }) => {
    const search = new URLSearchParams()
    if (params?.workflowId) search.set("workflowId", params.workflowId)
    if (params?.vendors?.length) search.set("vendors", params.vendors.join(","))
    const suffix = search.toString() ? `?${search}` : ""
    return fetcher<MesonAlertsResponse>(apiUrl(`/api/meson/alerts${suffix}`))
  },
  insights: () => fetcher<MesonInsightsResponse>(apiUrl("/api/meson/insights")),
  pageContext: (params: { page: string; entityId?: string }) => {
    const search = new URLSearchParams({ page: params.page })
    if (params.entityId) search.set("entity_id", params.entityId)
    return fetcher<MesonPageContextResponse>(apiUrl(`/api/meson/page-context?${search}`))
  },
  optimizations: (
    workflowId: string,
    workflowState?: Record<string, unknown>,
  ) =>
    workflowState
      ? postJson<MesonInsightsResponse>(
          apiUrl(`/api/meson/optimizations/${workflowId}`),
          { workflowState },
        )
      : fetcher<MesonInsightsResponse>(apiUrl(`/api/meson/optimizations/${workflowId}`)),
  preferences: () => fetcher<MesonPreferencesResponse>(apiUrl("/api/meson/preferences")),
  feedbackMetrics: (workflowId?: string) =>
    fetcher<MesonFeedbackMetricsResponse>(
      apiUrl(
        `/api/meson/feedback/metrics${workflowId ? `?workflowId=${encodeURIComponent(workflowId)}` : ""}`
      )
    ),
  feedback: (data: MesonFeedbackRequest) =>
    postJson<{ ok?: boolean }>(apiUrl("/api/meson/feedback"), data),
  edit: (data: {
    workflowId: string
    instruction: string
    workflowState?: Record<string, unknown>
  }) => postJson<MesonEditProposalResponse>(apiUrl("/api/meson/edit"), data),
  applyEdit: (data: { workflowId: string; proposalId: string }) =>
    postJson<MesonEditApplyResponse>(apiUrl("/api/meson/edit/apply"), data),
  editHistory: (workflowId: string) =>
    fetcher<{ proposals?: MesonEditHistoryItem[] }>(
      apiUrl(`/api/meson/edit/history/${workflowId}`)
    ),
  explain: (workflowId: string) =>
    postJson<MesonExplainResponse>(apiUrl(`/api/meson/explain/${workflowId}`), {}),
  nodeReliability: (workflowId: string) =>
    fetcher<MesonNodeReliabilityResponse>(
      apiUrl(`/api/meson/node-reliability/${workflowId}`)
    ),
}

export interface MesonEditProposalResponse {
  proposalId: string
  workflowId: string
  instruction: string
  summary: string
  before?: Record<string, unknown>
  after?: Record<string, unknown>
  diff?: {
    available?: boolean
    note?: string | null
    summary?: Record<string, number | boolean>
    added_nodes?: Array<Record<string, unknown>>
    removed_nodes?: Array<Record<string, unknown>>
    changed_nodes?: Array<Record<string, unknown>>
    prior?: Record<string, unknown> | null
  }
  confidence?: number | null
  confidenceIsEstimate?: boolean
  confidenceSource?: string
}

export interface MesonEditApplyResponse {
  workflowId: string
  proposalId: string
  applied?: boolean
  nodeCount?: number
  edgeCount?: number
  summary?: string
}

export interface MesonEditHistoryItem {
  proposalId?: string
  instruction?: string
  summary?: string
  applied?: boolean
  diff?: Record<string, unknown>
}

export interface MesonExplainResponse {
  workflowId: string
  explanation: string
  confidence?: number | null
  confidenceIsEstimate?: boolean
  confidenceSource?: string
}

export interface MesonNodeReliabilityResponse {
  workflowId?: string
  nodes?: Array<{
    nodeKey: string
    label?: string
    failed: number
    total: number
    message: string
  }>
  crossWorkflow?: Array<{
    reason: string
    count: number
    workflowCount: number
    workflowIds?: string[]
    message: string
  }>
}

// ============ Workflows ============
export const workflowsApi = {
  list: () => fetcher<WorkflowListResponse>(apiUrl("/api/workflows")),
  get: async (id: string) => {
    const payload = await fetcher<Workflow | { workflow: Workflow }>(apiUrl(`/api/workflows/${id}`))
    if (payload && typeof payload === "object" && "workflow" in payload && payload.workflow) {
      return payload.workflow
    }
    return payload as Workflow
  },
  create: (data: CreateWorkflowRequest) => postJson<Workflow>(apiUrl("/api/workflows"), data),
  fromGoal: (data: {
    goal: string
    department?: string
    connectors?: string[]
    successMetric?: string
    approvalRequired?: boolean
    orgContext?: string
    goalId?: string
    /** Core CH-70: the same id and body finish the draft already saved instead of creating another. */
    requestId?: string
  }, workspaceScope?: RequestWorkspaceScope) =>
    postJson<{ id: string; workflow?: Record<string, unknown> }>(
      apiUrl("/api/workflows/from-goal"),
      data,
      workspaceScope,
    ),
  update: (id: string, data: UpdateWorkflowRequest) =>
    patchJson<Workflow>(apiUrl(`/api/workflows/${id}`), data),
  delete: (id: string) => deleteRequest(apiUrl(`/api/workflows/${id}`)),
  
  // Nodes
  listNodes: (workflowId: string, versionId?: string) =>
    fetcher<{ nodes: WorkflowNode[] }>(
      apiUrl(`/api/workflows/${workflowId}/nodes${versionId ? `?version_id=${versionId}` : ""}`)
    ),
  createNode: (workflowId: string, data: Partial<WorkflowNode>) =>
    postJson<WorkflowNode>(apiUrl(`/api/workflows/${workflowId}/nodes`), data),
  updateNode: (workflowId: string, nodeId: string, data: Partial<WorkflowNode>) =>
    patchJson<WorkflowNode>(apiUrl(`/api/workflows/${workflowId}/nodes/${nodeId}`), data),
  deleteNode: (workflowId: string, nodeId: string) =>
    deleteRequest(apiUrl(`/api/workflows/${workflowId}/nodes/${nodeId}`)),
  
  // Edges
  listEdges: (workflowId: string, versionId?: string) =>
    fetcher<{ edges: WorkflowEdge[] }>(
      apiUrl(`/api/workflows/${workflowId}/edges${versionId ? `?version_id=${versionId}` : ""}`)
    ),
  createEdge: (workflowId: string, data: Partial<WorkflowEdge>) =>
    postJson<WorkflowEdge>(apiUrl(`/api/workflows/${workflowId}/edges`), data),
  deleteEdge: (workflowId: string, edgeId: string) =>
    deleteRequest(apiUrl(`/api/workflows/${workflowId}/edges/${edgeId}`)),
  
  // Versions
  listVersions: (workflowId: string) =>
    fetcher<{ versions: import("@/lib/workflows/versions").SavedVersion[] }>(apiUrl(`/api/workflows/${workflowId}/versions`)),
  versionChanges: (workflowId: string, versionId: string, against: string) =>
    fetcher<import("@/lib/workflows/versions").VersionChanges>(apiUrl(`/api/workflows/${workflowId}/versions/${versionId}/changes?against=${against}`)),
  activateVersion: (workflowId: string, versionId: string) =>
    postJson<{ active_version_id: string; version: number }>(apiUrl(`/api/workflows/${workflowId}/versions/${versionId}/activate`), {}),
  promoteVersion: (workflowId: string, versionId: string, toEnvironment: string) =>
    postJson<{ target_version_id: string; version: number; environment: string }>(
      apiUrl(`/api/workflows/${workflowId}/versions/${versionId}/promote`), { to_environment: toEnvironment }),
  
  // Schedules
  listSchedules: (workflowId: string) =>
    fetcher<{ schedules: WorkflowSchedule[] }>(apiUrl(`/api/workflows/${workflowId}/schedules`)),
  createSchedule: (
    workflowId: string,
    data: import("@/types/api").WorkflowScheduleWrite & {
      cron_expression?: string
      enabled?: boolean
    },
  ) => postJson<WorkflowSchedule>(apiUrl(`/api/workflows/${workflowId}/schedules`), data),
  updateSchedule: (
    workflowId: string,
    scheduleId: string,
    data: import("@/types/api").WorkflowScheduleWrite & Partial<WorkflowSchedule>,
  ) =>
    patchJson<WorkflowSchedule>(apiUrl(`/api/workflows/${workflowId}/schedules/${scheduleId}`), data),
  deleteSchedule: (workflowId: string, scheduleId: string) =>
    deleteRequest(apiUrl(`/api/workflows/${workflowId}/schedules/${scheduleId}`)),
  
  getBuilder: (workflowId: string) =>
    fetcher<{ workflow_id: string; name?: string; nodes: WorkflowNode[]; edges: WorkflowEdge[] }>(
      apiUrl(`/api/workflows/${workflowId}/builder`)
    ),
  saveBuilder: (workflowId: string, data: { nodes: unknown[]; edges: unknown[]; name?: string; description?: string }) =>
    apiFetch(apiUrl(`/api/workflows/${workflowId}/builder`), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }).then(async (response) => {
      if (!response.ok) {
        const error = await response.json().catch(() => ({}))
        throw new ApiRequestError(extractErrorMessage(error) || `Request failed: ${response.status}`, response.status, error)
      }
      return response.json()
    }),

  // Execution
  execute: (data: ExecuteWorkflowRequest) =>
    postJson<ExecuteWorkflowResponse>(apiUrl("/api/workflows/execute"), data),
  dryRun: (data: { workflow_id?: string; definition?: unknown; parameters?: unknown }) =>
    postJson<WorkflowDryRunResponse>(apiUrl("/api/workflows/dry-run"), data),

  // Module A outcome ops consumer (24h pass/fail by source + connector)
  executionOutcomesOpsSummary: () =>
    fetcher<{
      window_hours: number
      totals: { pass: number; fail: number; cancel: number; other?: number }
      pass_rate: number | null
      by_source: Array<{ source: string; pass: number; fail: number; cancel: number; pass_rate: number | null }>
      by_connector: Array<{
        connector: string
        pass: number
        fail: number
        cancel: number
        pass_rate: number | null
      }>
      event_count: number
    }>(apiUrl("/api/workflows/execution-outcomes/ops-summary")),

  // Predictive failure alerts (STA-122)
  listFailurePredictions: (params?: { workflowId?: string; status?: string }) => {
    const query = new URLSearchParams()
    if (params?.workflowId) query.set("workflowId", params.workflowId)
    if (params?.status) query.set("status", params.status)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<WorkflowFailureAlertsResponse>(apiUrl(`/api/workflows/failure-predictions${suffix}`))
  },
  dismissFailurePrediction: (alertId: string) =>
    postJson<{ alert: WorkflowFailureAlert }>(
      apiUrl(`/api/workflows/failure-predictions/${alertId}/dismiss`),
      {},
    ),
  scanFailurePredictions: (workflowId: string) =>
    postJson<WorkflowFailurePredictionScanResponse>(
      apiUrl(`/api/workflows/${workflowId}/failure-predictions/scan`),
      {},
    ),
  scanAllFailurePredictions: () =>
    postJson<OrgFailurePredictionScanResponse>(
      apiUrl("/api/workflows/failure-predictions/scan"),
      {},
    ),
  digitalTwin: (data: { workflow_id?: string; definition?: unknown; parameters?: unknown }) =>
    postJson<WorkflowDigitalTwinResponse>(apiUrl("/api/workflows/digital-twin"), data),
  resumeRun: (runId: string, data: ResumeGraphRunRequest, scope?: RequestWorkspaceScope) =>
    postJson<{ run_id: string; status: string; steps?: Record<string, unknown>[] }>(
      apiUrl(`/api/workflows/runs/${runId}/resume`),
      data,
      scope,
    ),
  getApprovalBatch: (runId: string) =>
    fetcher<{ batch: ApprovalBatchView | null }>(apiUrl(`/api/workflows/runs/${runId}/approval-batch`)),
  decideApprovalBatch: (runId: string, data: ApprovalBatchDecideRequest, scope?: RequestWorkspaceScope) =>
    postJson<{ batch: ApprovalBatchView; status?: string; run_id?: string }>(
      apiUrl(`/api/workflows/runs/${runId}/approval-batch/decide`),
      data,
      scope,
    ),
}

// ============ Schedules dashboard ============
export const schedulesApi = {
  list: (params?: SchedulesListParams) => {
    const query = new URLSearchParams()
    if (params?.workflowId) query.set("workflow_id", params.workflowId)
    if (params?.from) query.set("from", params.from)
    if (params?.to) query.set("to", params.to)
    if (params?.kinds?.length) query.set("kinds", params.kinds.join(","))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<SchedulesListResponse>(apiUrl(`/api/schedules${suffix}`))
  },
}

// ============ Runs ============
export const businessOutcomesApi = {
  get: (id: string) =>
    fetcher<{ businessOutcome: Record<string, unknown> }>(apiUrl(`/api/business-outcomes/${id}`)),
  list: (params?: { status?: string; lifecycleState?: string; integration?: string; limit?: number }) => {
    const search = new URLSearchParams()
    if (params?.status) search.set("status", params.status)
    if (params?.lifecycleState) search.set("lifecycleState", params.lifecycleState)
    if (params?.integration) search.set("integration", params.integration)
    if (params?.limit != null) search.set("limit", String(params.limit))
    const query = search.toString()
    return fetcher<{ businessOutcomes: Record<string, unknown>[]; count: number }>(
      apiUrl(`/api/business-outcomes${query ? `?${query}` : ""}`),
    )
  },
  exportMarkdown: async (id: string) => {
    // Use apiFetch so Bearer + org/environment headers are attached (raw fetch → 401).
    const res = await apiFetch(apiUrl(`/api/business-outcomes/${id}/export?format=markdown`), {
      headers: { accept: "text/markdown, text/plain, */*" },
    })
    if (!res.ok) throw new Error(`Export failed (${res.status})`)
    return res.text()
  },
}

export const workObjectsApi = {
  list: (params?: {
    objectType?: string
    department?: string
    status?: string
    priority?: string
    limit?: number
  }) => {
    const search = new URLSearchParams()
    if (params?.objectType) search.set("objectType", params.objectType)
    if (params?.department) search.set("department", params.department)
    if (params?.status) search.set("status", params.status)
    if (params?.priority) search.set("priority", params.priority)
    if (params?.limit != null) search.set("limit", String(params.limit))
    const query = search.toString()
    return fetcher<{ workObjects: Record<string, unknown>[]; count: number }>(
      apiUrl(`/api/work-objects${query ? `?${query}` : ""}`),
    )
  },
  get: (id: string, eventsLimit = 150) =>
    fetcher<{ workObject: Record<string, unknown>; events: Record<string, unknown>[] }>(
      apiUrl(`/api/work-objects/${id}?eventsLimit=${eventsLimit}`),
    ),
  coverage: () => fetcher<{ coverage: Record<string, unknown> }>(apiUrl("/api/work-objects/coverage")),
}

export const departmentPipelinesApi = {
  list: () => fetcher<{ pipelines: Record<string, unknown>[] }>(apiUrl("/api/department-pipelines")),
  byDepartment: (department: string) =>
    fetcher<{ pipeline: Record<string, unknown> }>(
      apiUrl(`/api/department-pipelines/by-department/${encodeURIComponent(department)}`),
    ),
  updateSyncBackPolicy: (body: {
    department: string
    sync_timing: "immediate" | "defer_to_milestone"
    defer_milestone_stage_id?: string | null
  }) =>
    apiFetch(apiUrl("/api/department-pipelines/sync-back-policy"), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).then(async (res) => {
      if (!res.ok) throw new Error(`Sync policy update failed (${res.status})`)
      return res.json() as Promise<{ policy: Record<string, unknown> }>
    }),
}

export const runsApi = {
  list: (filters?: { status?: string; workflow_id?: string; limit?: number; offset?: number }) => {
    const params = new URLSearchParams()
    if (filters?.status) params.set("status", filters.status)
    // Backend Query alias is workflowId (snake_case also accepted).
    if (filters?.workflow_id) params.set("workflowId", filters.workflow_id)
    if (filters?.limit) params.set("limit", String(filters.limit))
    if (filters?.offset) params.set("offset", String(filters.offset))
    const query = params.toString()
    return fetcher<RunListResponse>(apiUrl(`/api/runs${query ? `?${query}` : ""}`))
  },
  get: (id: string) => fetcher<Run>(apiUrl(`/api/runs/${id}`)),
  getWithSteps: (id: string) => fetcher<RunDetailResponse>(apiUrl(`/api/runs/${id}`)),
  getObservability: (id: string) =>
    fetcher<Record<string, unknown>>(apiUrl(`/api/runs/${id}/observability`)),
  cancel: async (id: string, scope?: RequestWorkspaceScope) => {
    const interrupt = await requestAgentInterrupt("workflow_run", id, "cancel", scope)
    return {
      success: true,
      interrupt: "cancel" as const,
      appliedEagerly: Boolean(interrupt.appliedEagerly),
    }
  },
  pause: async (id: string, scope?: RequestWorkspaceScope) => {
    const interrupt = await requestAgentInterrupt("workflow_run", id, "pause", scope)
    return {
      success: true,
      interrupt: "pause" as const,
      appliedEagerly: Boolean(interrupt.appliedEagerly),
    }
  },
  retry: (id: string, scope?: RequestWorkspaceScope) =>
    postJson<{ run_id?: string; status?: string; success?: boolean }>(apiUrl(`/api/runs/${id}/retry`), {}, scope),
  retryStep: (runId: string, stepId: string, scope?: RequestWorkspaceScope) =>
    postJson<{ success?: boolean; status?: string }>(apiUrl(`/api/runs/${runId}/steps/${stepId}/retry`), {}, scope),
  resumePaused: (id: string, scope?: RequestWorkspaceScope) =>
    postJson<{ success?: boolean; status?: string }>(apiUrl(`/api/runs/${id}/resume-paused`), {}, scope),
  rollback: (id: string, scope?: RequestWorkspaceScope) =>
    postJson<{ run_id?: string; status?: string }>(apiUrl(`/api/runs/${id}/rollback`), {}, scope),
  compensate: (id: string, scope?: RequestWorkspaceScope) => postJson<RunCompensationSummary>(apiUrl(`/api/runs/${id}/compensate`), {}, scope),
  interrupt: (id: string, signal: AgentInterruptRequest["signal"]) =>
    requestAgentInterrupt("workflow_run", id, signal).then((interrupt) => ({ interrupt })),
}

// ============ Agent interrupts (STA-108) ============
export const agentInterruptsApi = {
  request: (data: AgentInterruptRequest) =>
    requestAgentInterrupt(data.targetType, data.targetId, data.signal).then((interrupt) => ({ interrupt })),
}

// ============ Marketplace ============
export const marketplaceApi = {
  listRegistry: () =>
    fetcher<{ connectors: MarketplaceRegistryConnector[] }>(apiUrl("/api/marketplace/registry")),
  listSubmissions: (status?: string) => {
    const query = status ? `?status=${encodeURIComponent(status)}` : ""
    return fetcher<{ submissions: PartnerConnectorSubmission[] }>(
      apiUrl(`/api/marketplace/submissions${query}`)
    )
  },
  listMySubmissions: (status?: string) => {
    const query = status ? `?status=${encodeURIComponent(status)}` : ""
    return fetcher<{ submissions: PartnerConnectorSubmission[] }>(
      apiUrl(`/api/marketplace/submissions/mine${query}`)
    )
  },
  submit: (data: {
    manifest: Record<string, unknown>
    securityChecklist: PartnerSecurityChecklist
    packageSources?: Record<string, string>
  }) => postJson<{ submission: PartnerConnectorSubmission }>(apiUrl("/api/marketplace/submissions"), data),
  rescan: (id: string) =>
    postJson<{ submission: PartnerConnectorSubmission }>(
      apiUrl(`/api/marketplace/submissions/${id}/rescan`),
      {}
    ),
  listPrivateBundles: () =>
    fetcher<{ bundles: PrivateConnectorBundle[] }>(apiUrl("/api/marketplace/private-bundles")),
  uploadPrivateBundle: (data: {
    name: string
    manifest: Record<string, unknown>
    packageSources: Record<string, string>
    signingPublicKeyPem: string
    signature: string
  }) => postJson<{ bundle: PrivateConnectorBundle }>(apiUrl("/api/marketplace/private-bundles"), data),
  activatePrivateBundle: (id: string) =>
    postJson<{ bundle: PrivateConnectorBundle }>(
      apiUrl(`/api/marketplace/private-bundles/${id}/activate`),
      {}
    ),
  disablePrivateBundle: (id: string) =>
    postJson<{ bundle: PrivateConnectorBundle }>(
      apiUrl(`/api/marketplace/private-bundles/${id}/disable`),
      {}
    ),
  review: (id: string, data: { decision: "approve" | "reject"; notes?: string }) =>
    postJson<{
      submission: PartnerConnectorSubmission
      registry: MarketplaceRegistryConnector | null
    }>(apiUrl(`/api/marketplace/submissions/${id}/review`), data),
  sandboxStatus: () => fetcher<MarketplaceSandboxStatus>(apiUrl("/api/marketplace/sandbox")),
  provisionSandbox: () =>
    postJson<MarketplaceSandboxProvisionResult>(apiUrl("/api/marketplace/sandbox"), {}),
  resetSandbox: () =>
    postJson<MarketplaceSandboxProvisionResult>(apiUrl("/api/marketplace/sandbox/reset"), {}),
  runSandboxDemo: () =>
    postJson<MarketplaceSandboxDemoResult>(apiUrl("/api/marketplace/sandbox/demo"), {}),
  billingStatus: () => fetcher<MarketplaceBillingStatus>(apiUrl("/api/marketplace/billing/status")),
  connectOnboard: (data: { returnUrl: string; refreshUrl: string }) =>
    postJson<{ url: string; expiresAt?: number }>(
      apiUrl("/api/marketplace/billing/connect/onboard"),
      data
    ),
  syncConnectAccount: () =>
    postJson<{ account: MarketplaceBillingStatus["account"] }>(
      apiUrl("/api/marketplace/billing/connect/sync"),
      {}
    ),
  listPricing: () =>
    fetcher<{ pricing: MarketplacePartnerPricing[] }>(apiUrl("/api/marketplace/billing/pricing")),
  upsertPricing: (
    registryId: string,
    data: { pricingModel: "free" | "flat_monthly" | "per_invocation"; priceCents: number; currency?: string }
  ) =>
    putJson<{ pricing: MarketplacePartnerPricing }>(
      apiUrl(`/api/marketplace/billing/pricing/${registryId}`),
      data
    ),

  // Unified marketplace assets (MKT-5 / MKT-6)
  listAssets: (params?: {
    assetType?: string
    category?: string
    department?: string
    pricingType?: string
    visibility?: string
    featured?: boolean
    search?: string
    sort?: "recommended" | "newest" | "installs"
    limit?: number
    offset?: number
  }) => {
    const query = new URLSearchParams()
    if (params?.assetType) query.set("assetType", params.assetType)
    if (params?.category) query.set("category", params.category)
    if (params?.department) query.set("department", params.department)
    if (params?.pricingType) query.set("pricingType", params.pricingType)
    if (params?.visibility) query.set("visibility", params.visibility)
    if (params?.featured) query.set("featured", "true")
    if (params?.search) query.set("search", params.search)
    if (params?.sort) query.set("sort", params.sort)
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<MarketplaceAssetsListResponse>(apiUrl(`/api/marketplace/assets${suffix}`))
  },
  getAsset: (assetRef: string) =>
    fetcher<{ asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}`),
    ),
  installCheck: (assetRef: string) =>
    fetcher<MarketplaceAssetInstallCheck>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/install-check`),
    ),
  installAsset: (assetRef: string, installVariables?: Record<string, string>) =>
    postJson<MarketplaceAssetInstallResult>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/install`),
      installVariables ? { installVariables } : {},
    ),
  cloneAsset: (assetRef: string) =>
    postJson<MarketplaceAssetCloneResult>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/clone`),
      {},
    ),
  listCategories: () => fetcher<MarketplaceCategoriesResponse>(apiUrl("/api/marketplace/categories")),
  analyticsSummary: () =>
    fetcher<MarketplaceAnalyticsSummary>(apiUrl("/api/marketplace/analytics/summary")),
  analyticsRoi: (params?: { limit?: number }) => {
    const query = new URLSearchParams()
    if (params?.limit != null) query.set("limit", String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<MarketplaceRoiSummary>(apiUrl(`/api/marketplace/analytics/roi${suffix}`))
  },
  listFederatedConnectors: (params?: { search?: string; limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.search) query.set("search", params.search)
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<{ assets: MarketplaceFederatedConnectorSummary[]; total: number }>(
      apiUrl(`/api/marketplace/federated-connectors${suffix}`),
    )
  },
  assetEntitlement: (assetRef: string) =>
    fetcher<MarketplaceAssetEntitlementStatus>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/entitlement`),
    ),
  assetCheckout: (assetRef: string, data: { successUrl: string; cancelUrl: string }) =>
    postJson<MarketplaceAssetCheckoutResult>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/checkout`),
      data,
    ),
  syncPublisherPayouts: () =>
    postJson<{
      sync: MarketplacePublisherPayoutSyncResult
      summary: MarketplaceAssetPayoutSummary
    }>(apiUrl("/api/marketplace/publisher/payouts/sync"), {}),
  publisherRevenueAnalytics: () =>
    fetcher<MarketplacePublisherRevenueAnalytics>(apiUrl("/api/marketplace/publisher/analytics")),
  listAssetReviews: (assetRef: string, params?: { limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<MarketplaceReviewsResponse>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/reviews${suffix}`),
    )
  },
  upsertAssetReview: (
    assetRef: string,
    data: { rating: number; title?: string; body?: string },
  ) =>
    putJson<{ review: import("@/types/api").MarketplaceReview }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/reviews/mine`),
      data,
    ),
  deleteAssetReview: (assetRef: string) =>
    deleteJson<{ deleted: boolean; assetId: string }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/reviews/mine`),
    ),
  saveAsset: (assetRef: string) =>
    postJson<{ saved: boolean }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/save`),
      {},
    ),
  unsaveAsset: (assetRef: string) =>
    deleteJson<{ saved: boolean }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/save`),
    ),
  listSaves: (params?: { limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<MarketplaceSavesListResponse>(apiUrl(`/api/marketplace/saves${suffix}`))
  },
  listInstalls: (params?: { status?: string; assetId?: string; limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.status) query.set("status", params.status)
    if (params?.assetId) query.set("assetId", params.assetId)
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<MarketplaceInstallsListResponse>(apiUrl(`/api/marketplace/installs${suffix}`))
  },
  listOrgAssets: (params?: { status?: string; reviewScope?: string; limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.status) query.set("status", params.status)
    if (params?.reviewScope) query.set("reviewScope", params.reviewScope)
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<MarketplaceAssetsListResponse>(apiUrl(`/api/marketplace/org/assets${suffix}`))
  },
  createOrgAsset: (body: {
    slug: string
    title: string
    assetType: "ai_agent" | "workflow" | "knowledge_pack" | "department_pack" | "connector_config" | "capability_package"
    config: Record<string, unknown>
    description?: string
    category?: string
    department?: string
    tags?: string[]
    businessOutcome?: string
    useCase?: string
    estimatedHoursSaved?: number
    pricingType?: "free" | "paid" | "subscription"
    priceCents?: number
  }) =>
    postJson<{ created: boolean; asset: MarketplaceAssetDetail }>(
      apiUrl("/api/marketplace/assets"),
      body,
    ),
  submitAssetForReview: (assetRef: string) =>
    postJson<{ submitted: boolean; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/submit-for-review`),
      {},
    ),
  approveOrgAsset: (assetRef: string) =>
    postJson<{ approved: boolean; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/approve`),
      {},
    ),
  updateOrgAsset: (
    assetRef: string,
    body: {
      slug?: string
      title?: string
      description?: string
      category?: string
      department?: string
      tags?: string[]
      config?: Record<string, unknown>
      businessOutcome?: string | null
      useCase?: string | null
      estimatedHoursSaved?: number | null
      pricingType?: "free" | "paid" | "subscription"
      priceCents?: number
      currency?: string
    },
  ) =>
    patchJson<{ updated: boolean; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}`),
      body,
    ),
  updateOrgAssetPricing: (
    assetRef: string,
    body: { pricingType: "free" | "paid" | "subscription"; priceCents: number; currency?: string },
  ) =>
    patchJson<{ updated: boolean; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/pricing`),
      body,
    ),
  archiveOrgAsset: (assetRef: string) =>
    deleteJson<{ archived: boolean; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}`),
    ),
  listAssetVersions: (assetRef: string) =>
    fetcher<{
      assetId: string
      slug?: string
      currentVersion: number
      versions: {
        versionNumber: number
        changeSummary?: string | null
        publishedAt?: string | null
        publishedBy?: string | null
        isCurrent: boolean
      }[]
    }>(apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/versions`)),
  rollbackAssetVersion: (assetRef: string, version: number) =>
    postJson<{
      rolledBack: boolean
      assetId: string
      slug?: string
      previousVersion: number
      currentVersion: number
      restoredFromVersion: number
    }>(apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/rollback`), { version }),
  rejectOrgAsset: (assetRef: string, reason: string) =>
    postJson<{ rejected: boolean; reason: string; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/reject`),
      { reason },
    ),
  uninstallAsset: (assetRef: string) =>
    postJson<{ uninstalled: boolean; installId: string; assetId: string; slug?: string }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/uninstall`),
      {},
    ),
  getPublisherProfile: () =>
    fetcher<{ publisher: MarketplacePublisherProfile | null }>(apiUrl("/api/marketplace/publisher/me")),
  onboardPublisher: (body: {
    displayName: string
    slug?: string
    description?: string
    websiteUrl?: string
    logoUrl?: string
  }) => postJson<{ onboarded: boolean; publisher: MarketplacePublisherProfile }>(
    apiUrl("/api/marketplace/publisher/onboard"),
    body,
  ),
  submitAssetForPublicReview: (assetRef: string) =>
    postJson<{ submitted: boolean; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/assets/${encodeURIComponent(assetRef)}/submit-for-public-review`),
      {},
    ),
  listPlatformReviewQueue: (params?: { limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<MarketplaceAssetsListResponse>(apiUrl(`/api/marketplace/platform/review-queue${suffix}`))
  },
  getPlatformReviewAsset: (assetRef: string) =>
    fetcher<{ asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/platform/assets/${encodeURIComponent(assetRef)}/review`),
    ),
  listPlatformCatalog: (params?: {
    featured?: boolean
    verified?: boolean
    search?: string
    limit?: number
    offset?: number
  }) => {
    const query = new URLSearchParams()
    if (params?.featured) query.set("featured", "true")
    if (params?.verified) query.set("verified", "true")
    if (params?.search) query.set("search", params.search)
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<MarketplaceAssetsListResponse>(apiUrl(`/api/marketplace/platform/catalog${suffix}`))
  },
  approvePlatformAsset: (assetRef: string) =>
    postJson<{ approved: boolean; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/platform/assets/${encodeURIComponent(assetRef)}/approve`),
      {},
    ),
  rejectPlatformAsset: (assetRef: string, reason: string) =>
    postJson<{ rejected: boolean; reason: string; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/platform/assets/${encodeURIComponent(assetRef)}/reject`),
      { reason },
    ),
  setPlatformAssetFeatured: (assetRef: string, enabled: boolean) =>
    postJson<{ featured: boolean; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/platform/assets/${encodeURIComponent(assetRef)}/featured`),
      { enabled },
    ),
  setPlatformAssetVerified: (assetRef: string, enabled: boolean) =>
    postJson<{ verified: boolean; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/platform/assets/${encodeURIComponent(assetRef)}/verified`),
      { enabled },
    ),
  updatePlatformAssetPricing: (
    assetRef: string,
    body: { pricingType: "free" | "paid" | "subscription"; priceCents: number; currency?: string },
  ) =>
    patchJson<{ updated: boolean; asset: MarketplaceAssetDetail }>(
      apiUrl(`/api/marketplace/platform/assets/${encodeURIComponent(assetRef)}/pricing`),
      body,
    ),
}

export interface PortableCapabilitySecurityScan {
  risk?: "low" | "moderate" | "high" | "blocked" | string
  blocked?: boolean
  findings?: Array<{ severity?: string; code?: string; path?: string | null; detail?: string }>
  externalHosts?: string[]
  oauthScopes?: string[]
  requiredSecrets?: string[]
  scriptsScanned?: number
  promptFilesScanned?: number
  executionPerformed?: boolean
  limitations?: string
}

export interface PortableCapabilityPackage {
  id?: string
  name: string
  package_format?: string
  version?: string | null
  description?: string | null
  license?: string | null
  license_policy?: "allow" | "review" | "block" | string
  risk_level?: "low" | "moderate" | "high" | "blocked" | string
  source_type?: string
  source_uri?: string | null
  source_commit_sha?: string | null
  source_package_path?: string | null
  publisher_name?: string | null
  publisher_trusted?: boolean
  publisher_trust_scope?: "none" | "organization" | "marketplace_verified" | string
  publisher_verified?: boolean
  marketplace_publisher_id?: string | null
  signature_status?: string
  content_digest?: string | null
  status?: string
  installed_at?: string
  inspection?: Record<string, unknown>
  security_scan?: PortableCapabilitySecurityScan
}

export interface CapabilityMarketplaceSource {
  id?: string
  name: string
  repository_url: string
  branch: string
  root_path?: string
  auto_sync?: boolean
  approval_required?: boolean
  status?: string
  last_synced_at?: string | null
  last_sync_status?: string | null
}

export interface CapabilityMarketplaceCandidate {
  id: string
  marketplace_source_id: string
  package_path: string
  name: string
  package_format: string
  version?: string | null
  description?: string | null
  license?: string | null
  license_policy: string
  risk_level: string
  content_digest?: string | null
  status: "pending_review" | "approved" | "rejected" | "installed" | "stale" | string
  inspection?: Record<string, unknown>
  security_scan?: PortableCapabilitySecurityScan
  discovered_at?: string
  review_notes?: string | null
}

export interface MCPAdminServer {
  id: string
  server_name: string
  server_url: string
  transport: string
  auth_type: string
  enabled: boolean
  verified_by_gravitre?: boolean
  source_capability_package_id?: string | null
  activation_state?: "pending_review" | "configured" | "disabled" | string
  created_at?: string
}

export interface MCPAdminTool {
  id: string
  server_id: string
  tool_name: string
  tool_description?: string | null
  capability_tier: "read" | "write" | string
  requires_approval?: boolean
  enabled: boolean
  risk_level?: string
  created_at?: string
}

export const mcpAdminApi = {
  listServers: () =>
    fetcher<{ servers: MCPAdminServer[] }>(apiUrl("/api/admin/mcp/servers")),
  createServer: (body: {
    serverName: string
    serverUrl: string
    authType: "none" | "bearer" | "api_key"
    authConfig?: { bearer_token?: string; api_key?: string; header?: string }
  }) =>
    postJson<{ server: MCPAdminServer }>(apiUrl("/api/admin/mcp/servers"), {
      ...body,
      transport: "streamable_http",
      enabled: true,
    }),
  patchServer: (serverId: string, enabled: boolean) =>
    patchJson<{ server: MCPAdminServer }>(
      apiUrl(`/api/admin/mcp/servers/${encodeURIComponent(serverId)}`),
      { enabled },
    ),
  configureServerAuth: (
    serverId: string,
    body: {
      authType: "none" | "bearer" | "api_key"
      authConfig?: { bearer_token?: string; api_key?: string; header?: string }
    },
  ) =>
    patchJson<{ server: MCPAdminServer; credentialsStored: boolean }>(
      apiUrl(`/api/admin/mcp/servers/${encodeURIComponent(serverId)}/auth`),
      body,
    ),
  discoverTools: (serverId: string) =>
    postJson<{ tools: MCPAdminTool[]; count: number }>(
      apiUrl(`/api/admin/mcp/servers/${encodeURIComponent(serverId)}/discover`),
      {},
    ),
  listTools: () =>
    fetcher<{ tools: MCPAdminTool[] }>(apiUrl("/api/admin/mcp/tools")),
  patchTool: (toolId: string, enabled: boolean) =>
    patchJson<{ tool: MCPAdminTool }>(
      apiUrl(`/api/admin/mcp/tools/${encodeURIComponent(toolId)}`),
      { enabled },
    ),
}

export const portableCapabilitiesApi = {
  developerKit: () =>
    fetcher<{
      manifestSchema: string
      schemaVersion: string
      template: Record<string, unknown>
      supportedPortableActivation: Record<string, string>
      declarationOnly: Record<string, string>
      security: Record<string, unknown>
      distribution: Record<string, boolean>
    }>(apiUrl("/api/capabilities/developer-kit")),
  listPackages: () =>
    fetcher<{ items: PortableCapabilityPackage[] }>(apiUrl("/api/capabilities/packages")),
  listCommunityCatalog: (params?: { query?: string; sourceKey?: string }) => {
    const query = new URLSearchParams()
    if (params?.query) query.set("query", params.query)
    if (params?.sourceKey) query.set("source_key", params.sourceKey)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<{
      items: Array<{
        id: string
        name: string
        kind: "skill" | "plugin" | "mcp" | string
        publisher: string
        sourceKey: string
        sourceName: string
        repositoryUrl: string
        branch: string
        packagePath: string
        sourceUrl: string
        trust: string
        status: string
        runtimeEnabled: false
        commitSha: string
      }>
      sources: Array<{
        key: string
        name: string
        publisher: string
        repositoryUrl: string
        branch: string
        rootPath: string
        kind: string
        trust: string
      }>
      errors: Array<{ sourceKey: string; message: string }>
      adminOnly: true
      activationPolicy: "review_required"
    }>(apiUrl(`/api/capabilities/community-catalog${suffix}`))
  },
  stageCommunityCatalog: (sourceKey: string) =>
    postJson<{
      sourceId: string
      sourceKey: string
      status: string
      sync: {
        discovered: number
        ingested: number
        rejected: Array<{ root: string; name: string; reason: string }>
        candidates?: CapabilityMarketplaceCandidate[]
        installed?: number
      }
      approvalRequired: true
      installed: 0
    }>(
      apiUrl(`/api/capabilities/community-catalog/${encodeURIComponent(sourceKey)}/stage`),
      {},
    ),
  usage: (days = 30) =>
    fetcher<{
      windowDays: number
      totalEvents: number
      reasoningSelections: number
      mcpExecutions: number
      topCapabilities: Array<{ packageId: string; name: string; events: number }>
      surfaces: Record<string, number>
      contentStored: false
    }>(apiUrl(`/api/capabilities/usage?days=${encodeURIComponent(String(days))}`)),
  listTrustedPublishers: () =>
    fetcher<{
      items: Array<{
        id: string
        publisher_name: string
        key_fingerprint: string
        status: string
        created_at?: string
      }>
    }>(apiUrl("/api/capabilities/trusted-publishers")),
  addTrustedPublisher: (body: { publisherName: string; publicKeyPem: string; marketplacePublisherSlug?: string }) =>
    postJson<{
      publisher: {
        id?: string
        publisher_name: string
        key_fingerprint: string
        status: string
      }
    }>(apiUrl("/api/capabilities/trusted-publishers"), body),
  listMarketplaces: () =>
    fetcher<{ items: CapabilityMarketplaceSource[] }>(apiUrl("/api/capabilities/marketplaces")),
  addMarketplace: (body: {
    name: string
    repositoryUrl: string
    branch?: string
    rootPath?: string
    autoSync?: boolean
    approvalRequired?: boolean
  }) =>
    postJson<{ marketplace: CapabilityMarketplaceSource }>(
      apiUrl("/api/capabilities/marketplaces"),
      body,
    ),
  syncMarketplace: (sourceId: string) =>
    postJson<{
      sync: {
        discovered: number
        ingested: number
        rejected: Array<{ root: string; name: string; reason: string }>
        candidates?: CapabilityMarketplaceCandidate[]
        approvalRequired: boolean
        installed?: number
      }
      sourceId: string
      status: string
    }>(apiUrl(`/api/capabilities/marketplaces/${encodeURIComponent(sourceId)}/sync`), {}),
  listCandidates: (params?: { sourceId?: string; status?: string }) => {
    const query = new URLSearchParams()
    if (params?.sourceId) query.set("source_id", params.sourceId)
    if (params?.status) query.set("candidate_status", params.status)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<{ items: CapabilityMarketplaceCandidate[] }>(
      apiUrl(`/api/capabilities/marketplace-candidates${suffix}`),
    )
  },
  reviewCandidate: (
    candidateId: string,
    body: { decision: "approve" | "reject"; notes?: string },
  ) =>
    postJson<{ candidate: CapabilityMarketplaceCandidate }>(
      apiUrl(`/api/capabilities/marketplace-candidates/${encodeURIComponent(candidateId)}/review`),
      body,
    ),
  installCandidate: (candidateId: string) =>
    postJson<{ package: PortableCapabilityPackage; candidateId: string }>(
      apiUrl(`/api/capabilities/marketplace-candidates/${encodeURIComponent(candidateId)}/install`),
      {},
    ),
  reviewPackage: (
    packageId: string,
    body: { status: "installed" | "quarantined" | "disabled"; notes?: string },
  ) =>
    postJson<{ package: PortableCapabilityPackage; reviewed: boolean }>(
      apiUrl(`/api/capabilities/packages/${encodeURIComponent(packageId)}/review`),
      body,
    ),
  inspectBundle: (body: {
    files: Record<string, string>
    sourceType?: "manual" | "github" | "zip" | "mcp" | "marketplace"
    sourceUri?: string
  }) =>
    postJson<{
      inspection: Record<string, unknown>
      installationAllowed: boolean
      activationPlan: Record<string, unknown>
      resources: Array<{ path: string; kind: string; executable: boolean }>
      ignoredFiles: string[]
    }>(apiUrl("/api/capabilities/packages/inspect-bundle"), body),
  installBundle: (body: {
    files: Record<string, string>
    sourceType?: "manual" | "github" | "zip" | "mcp" | "marketplace"
    sourceUri?: string
  }) =>
    postJson<{
      package: PortableCapabilityPackage
      inspection: Record<string, unknown>
      activationPlan: Record<string, unknown>
      resourceCount: number
      directExecutionEnabled: false
    }>(apiUrl("/api/capabilities/packages/install-bundle"), body),
  listResources: (packageId: string) =>
    fetcher<{ items: Array<{ id: string; path: string; kind: string; content?: string | null; executable: boolean }> }>(
      apiUrl(`/api/capabilities/packages/${encodeURIComponent(packageId)}/resources`),
    ),
  validatePackage: (packageId: string) =>
    fetcher<{
      packageId: string
      readyForMarketplace: boolean
      errorCount: number
      warningCount: number
      executionPerformed: false
      checks: Array<{
        key: string
        passed: boolean
        severity: "error" | "warning" | "info" | string
        message: string
      }>
    }>(apiUrl(`/api/capabilities/packages/${encodeURIComponent(packageId)}/validate`)),
  listVersions: (packageId: string) =>
    fetcher<{
      items: Array<{
        id: string
        package_id: string
        content_digest?: string | null
        package_version?: string | null
        snapshot?: Record<string, unknown>
        recorded_by?: string | null
        recorded_at?: string | null
      }>
    }>(apiUrl(`/api/capabilities/packages/${encodeURIComponent(packageId)}/versions`)),
  rollbackVersion: (packageId: string, versionId: string) =>
    postJson<{
      package: PortableCapabilityPackage
      restoredFromVersionId: string
      status?: string
      requiresReview: boolean
    }>(
      apiUrl(
        `/api/capabilities/packages/${encodeURIComponent(packageId)}/versions/${encodeURIComponent(versionId)}/rollback`,
      ),
      {},
    ),
  prepareMcp: (packageId: string) =>
    postJson<{
      prepared: Array<Record<string, unknown>>
      blocked: Array<Record<string, unknown>>
      enabled: number
      credentialsCopiedFromPackage: boolean
      executionOwner: string
    }>(
      apiUrl(`/api/capabilities/packages/${encodeURIComponent(packageId)}/prepare-mcp`),
      {},
    ),
  listBindings: (packageId: string) =>
    fetcher<{
      items: Array<{
        id: string
        package_id: string
        component_kind: "agent" | "play" | "template" | "trigger"
        component_name: string
        target_type: "agent" | "play" | "workflow" | "workflow_schedule" | "marketplace_asset"
        target_id: string
        enabled: boolean
        created_at?: string
      }>
    }>(apiUrl(`/api/capabilities/packages/${encodeURIComponent(packageId)}/bindings`)),
  createBinding: (
    packageId: string,
    body: {
      componentKind: "agent" | "play" | "template" | "trigger"
      componentName: string
      targetType: "agent" | "play" | "workflow" | "workflow_schedule" | "marketplace_asset"
      targetId: string
    },
  ) =>
    postJson<{
      binding: Record<string, unknown>
      executionOwner: string
      targetCreated: false
    }>(
      apiUrl(`/api/capabilities/packages/${encodeURIComponent(packageId)}/bindings`),
      body,
    ),
  deleteBinding: (packageId: string, bindingId: string) =>
    deleteJson<{ deleted: boolean; bindingId: string }>(
      apiUrl(
        `/api/capabilities/packages/${encodeURIComponent(packageId)}/bindings/${encodeURIComponent(bindingId)}`,
      ),
    ),
  createMarketplaceDraft: (
    packageId: string,
    body: {
      slug: string
      title?: string
      description?: string
      category?: string
      department?: string
      pricingType?: "free" | "paid" | "subscription"
      priceCents?: number
    },
  ) =>
    postJson<{
      created: boolean
      asset: MarketplaceAssetDetail
      sourcePackageId: string
      sourceCommitSha: string
      contentDigest: string
      next: { internalReview: string; publicReview: string }
    }>(
      apiUrl(`/api/capabilities/packages/${encodeURIComponent(packageId)}/marketplace-draft`),
      body,
    ),
  inspectZip: (file: File) => {
    const form = new FormData()
    form.append("archive", file)
    return postForm<{
      inspection: Record<string, unknown>
      installationAllowed: boolean
      securityScan?: PortableCapabilitySecurityScan
      activationPlan: Record<string, unknown>
      resources: Array<{ path: string; kind: string; executable: boolean }>
      ignoredFiles: string[]
      fileName?: string | null
    }>(apiUrl("/api/capabilities/packages/inspect-zip"), form)
  },
  installZip: (
    file: File,
    options?: { sourceUri?: string; signingPublicKeyPem?: string; signature?: string },
  ) => {
    const form = new FormData()
    form.append("archive", file)
    if (options?.sourceUri) form.append("sourceUri", options.sourceUri)
    if (options?.signingPublicKeyPem) form.append("signingPublicKeyPem", options.signingPublicKeyPem)
    if (options?.signature) form.append("signature", options.signature)
    return postForm<{
      package: PortableCapabilityPackage
      inspection: Record<string, unknown>
      activationPlan: Record<string, unknown>
      resourceCount: number
      securityScan?: PortableCapabilitySecurityScan
      directExecutionEnabled: false
      fileName?: string | null
    }>(apiUrl("/api/capabilities/packages/install-zip"), form)
  },
}

// ============ Approvals ============
export const approvalsApi = {
  list: () => fetcher<{ approvals: Run[] }>(apiUrl("/api/approvals")),
  approve: (runId: string, data?: ApproveRejectRequest, scope?: RequestWorkspaceScope) =>
    postJson<Run>(apiUrl(`/api/approvals/${runId}/approve`), data || {}, scope),
  reject: (runId: string, data?: ApproveRejectRequest, scope?: RequestWorkspaceScope) =>
    postJson<Run>(apiUrl(`/api/approvals/${runId}/reject`), data || {}, scope),
  /** Rewrites a pending request's arguments; approving afterwards runs the edited version. */
  edit: (id: string, parameters: Record<string, unknown>, scope?: RequestWorkspaceScope) =>
    postJson<{ approval_id: string; edited_at: string }>(apiUrl(`/api/approvals/${id}/edit`), { parameters }, scope),
  /** Hides a pending request until `until` (ISO time); null brings it back now. */
  snooze: (id: string, until: string | null, scope?: RequestWorkspaceScope) =>
    postJson<{ approval_id: string; snoozed_until: string | null }>(apiUrl(`/api/approvals/${id}/snooze`), { until }, scope),
  delegate: (id: string, userId: string, note?: string, scope?: RequestWorkspaceScope) =>
    postJson<{ approval_id: string; delegated_to: string }>(apiUrl(`/api/approvals/${id}/delegate`), {
      userId,
      note: note || null,
    }, scope),
  delegates: () =>
    fetcher<{ delegates: { id: string; name: string; role: string | null }[] }>(apiUrl("/api/approvals/delegates")),
}

// ============ Connectors ============
export const connectorsApi = {
  list: (workspaceScope?: RequestWorkspaceScope) =>
    fetcher<ConnectorListResponse>(apiUrl("/api/connectors"), { workspaceScope }),
  actionCatalog: async () => {
    const snapshot = await fetcher<import("@/lib/capabilities").CapabilitySnapshot>(
      apiUrl("/api/capabilities")
    )
    const { capabilitySnapshotToActionCatalog } = await import("@/lib/capabilities")
    return capabilitySnapshotToActionCatalog(snapshot)
  },
  actionCatalogForVendor: async (vendor: string) => {
    const snapshot = await fetcher<import("@/lib/capabilities").CapabilitySnapshot>(
      apiUrl("/api/capabilities")
    )
    const { capabilitySnapshotToActionCatalog } = await import("@/lib/capabilities")
    const catalog = capabilitySnapshotToActionCatalog(snapshot)
    const row = catalog.vendors.find((item) => item.vendor === vendor)
    if (!row) throw new Error(`Connector capability not found for ${vendor}`)
    return row
  },
  sourceActionDestinationCoverage: () =>
    fetcher<{
      summary: {
        vendorCount: number
        sourceCount: number
        actionCount: number
        destinationCount: number
        sourceCoveragePct: number
        actionCoveragePct: number
        destinationCoveragePct: number
      }
      rows: Array<{
        vendor: string
        integrationClass: string
        source: boolean
        action: boolean
        destination: boolean
        reason: string
      }>
    }>(apiUrl("/api/connectors/catalog/source-action-destination")),
  get: (id: string) => fetcher<Connector>(apiUrl(`/api/connectors/${id}`)),
  create: (data: CreateConnectorRequest) => postJson<Connector>(apiUrl("/api/connectors"), data),
  update: (id: string, data: Partial<Connector>) =>
    patchJson<Connector>(apiUrl(`/api/connectors/${id}`), data),
  delete: (id: string, confirmName: string) =>
    postJson<void>(apiUrl(`/api/connectors/${id}/delete`), { confirmName }),
  sync: (id: string, fullSync?: boolean) =>
    postJson<{ status: string }>(apiUrl(`/api/connectors/${id}/sync`), { fullSync }),
  testConnection: (id: string) =>
    postJson<{ success: boolean; message?: string }>(apiUrl(`/api/connectors/${id}/test`), {}),
  activity: (id: string, limit = 50) =>
    fetcher<{
      events: Array<{ id: string; action: string; actorId?: string | null; metadata: Record<string, unknown>; createdAt: string | null }>
      total: number
    }>(apiUrl(`/api/connectors/${id}/activity?limit=${limit}`)),
  managedCatalog: () => fetcher<{ configured: boolean; inventoryChecked?: boolean; connectors: Array<{ vendor: string; available: boolean; setupReason?: string | null; nativeFallback?: boolean; authMode?: string; inputFields?: import("./managed-oauth-dialog").OAuthInputField[]; actions: string[]; support: string }> }>(apiUrl("/api/connectors/managed-auth/catalog")),
  startManagedAuth: (vendor: string, data: { name: string; connectorId?: string; connectionConfig?: Record<string, string> }) =>
    postJson<{ connectorId: string; sessionToken: string; attemptId: string; integrationId: string; reconnect: boolean; connectionConfig: Record<string, string>; expiresAt?: string }>(
      apiUrl(`/api/connectors/managed-auth/${vendor}/session`), data
    ),
  managedAuthStatus: (connectorId: string) =>
    fetcher<{ connected: boolean; status: string; confirmedAttemptId?: string }>(apiUrl(`/api/connectors/managed-auth/${connectorId}/status`)),
  startOAuth: (
    provider: string,
    data: {
      name: string
      connectorId?: string
      redirectPath?: string
      subdomain?: string
      instanceUrl?: string
      tenantUrl?: string
      tenant?: string
      munchkinId?: string
      owner?: string
      repo?: string
    }
  ) =>
    postJson<{ authorizationUrl: string; connectorId: string; state: string }>(
      apiUrl(`/api/connectors/oauth/${provider}/start`),
      data
    ),
  reconnectOAuth: (
    provider: string,
    connectorId: string,
    name: string,
    extra?: { subdomain?: string; instanceUrl?: string; owner?: string; repo?: string }
  ) =>
    postJson<{ authorizationUrl: string; connectorId: string; state: string }>(
      apiUrl(`/api/connectors/oauth/${provider}/start`),
      { name, connectorId, redirectPath: "/connectors", ...extra }
    ),
  plaidCreateLinkToken: (data?: { name?: string; connectorId?: string; redirectUri?: string }) =>
    postJson<{
      linkToken: string
      expiration?: string
      plaidEnv?: string
      apiBase?: string
      redirectUri?: string
    }>(apiUrl("/api/connectors/plaid/link-token"), data || {}),
  plaidExchangePublicToken: (data: {
    publicToken: string
    name?: string
    connectorId?: string
    metadata?: Record<string, unknown>
  }) =>
    postJson<{
      success: boolean
      connectorId: string
      plaidEnv?: string
      itemId?: string
    }>(apiUrl("/api/connectors/plaid/exchange"), data),
  listGoogleAnalyticsProperties: (connectorId: string) =>
    fetcher<{
      connectorId: string
      properties: Array<{
        property_id: string
        property_resource?: string
        display_name?: string
        account_name?: string
      }>
      linkedPropertyId?: string
      linkedPropertyName?: string
    }>(apiUrl(`/api/connectors/${connectorId}/google-analytics/properties`)),
  linkGoogleAnalyticsProperty: (
    connectorId: string,
    data: { propertyId: string; propertyName?: string }
  ) =>
    putJson<{ connectorId: string; propertyId: string; propertyName?: string; status: string }>(
      apiUrl(`/api/connectors/${connectorId}/google-analytics/property`),
      data
    ),
  listGoogleSearchConsoleSites: (connectorId: string) =>
    fetcher<{
      connectorId: string
      sites: Array<{ site_url: string; permission_level?: string }>
      linkedSiteUrl?: string
      linkedPermissionLevel?: string
    }>(apiUrl(`/api/connectors/${connectorId}/google-search-console/sites`)),
  linkGoogleSearchConsoleSite: (
    connectorId: string,
    data: { siteUrl: string; permissionLevel?: string }
  ) =>
    putJson<{ connectorId: string; siteUrl: string; permissionLevel?: string; status: string }>(
      apiUrl(`/api/connectors/${connectorId}/google-search-console/site`),
      data
    ),
  listGoogleAdsCustomers: (connectorId: string) =>
    fetcher<{
      connectorId: string
      customers: Array<{ customer_id: string; resource_name?: string }>
      linkedCustomerId?: string
      loginCustomerId?: string
      developerTokenConfigured?: boolean
    }>(apiUrl(`/api/connectors/${connectorId}/google-ads/customers`)),
  linkGoogleAdsCustomer: (
    connectorId: string,
    data: { customerId: string; loginCustomerId?: string; descriptiveName?: string }
  ) =>
    putJson<{
      connectorId: string
      customerId: string
      loginCustomerId?: string | null
      status: string
    }>(apiUrl(`/api/connectors/${connectorId}/google-ads/customer`), data),
}

// ============ Sources ============
export const sourcesApi = {
  list: () => fetcher<SourceListResponse>(apiUrl("/api/sources")),
  listTypes: (params?: { category?: string; search?: string }) => {
    const query = new URLSearchParams()
    if (params?.category) query.set("category", params.category)
    if (params?.search) query.set("search", params.search)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<DataSourceTypesResponse>(apiUrl(`/api/sources/types${suffix}`))
  },
  listConnectors: (vendor: string) =>
    fetcher<{ connectors: SourceConnectorOption[] }>(apiUrl(`/api/sources/connectors?vendor=${encodeURIComponent(vendor)}`)),
  get: (id: string) => fetcher<{ source: SourceDetail }>(apiUrl(`/api/sources/${id}`)),
  create: (data: CreateSourceRequest) => postJson<{ id: string; typeId?: string }>(apiUrl("/api/sources"), data),
  update: (id: string, data: Partial<Source>) => patchJson<Source>(apiUrl(`/api/sources/${id}`), data),
  delete: (id: string) => deleteRequest(apiUrl(`/api/sources/${id}`)),
  sync: (id: string) => postJson<{ success?: boolean; status: string; tables?: number; records?: number; error?: string | null }>(apiUrl(`/api/sources/${id}/sync`), {}),
  testConnection: (data: { typeId: string; config?: Record<string, unknown>; connectionString?: string }) =>
    postJson<DataSourceTestResponse>(apiUrl("/api/sources/test"), data),
  testExisting: (id: string) => postJson<DataSourceTestResponse>(apiUrl(`/api/sources/${id}/test`), {}),
  getSchema: (id: string) => fetcher<{ tables: unknown[]; tableCount: number }>(apiUrl(`/api/sources/${id}/schema`)),
  getSyncHistory: (id: string) => fetcher<{ history: SourceSyncHistoryItem[] }>(apiUrl(`/api/sources/${id}/sync-history`)),
  listAgentAssignments: (sourceId: string) =>
    fetcher<{
      sourceId: string
      sourceName: string
      assignedCount: number
      agents: Array<{
        agentId: string
        agentName: string
        department?: string
        role?: string
        assigned: boolean
        assignmentId?: string | null
        freshnessStatus?: string | null
        lastSyncedAt?: string | null
      }>
    }>(apiUrl(`/api/sources/${sourceId}/agent-assignments`)),
  query: (id: string, question: string) =>
    postJson<DataSourceQueryResponse>(apiUrl(`/api/sources/${id}/query`), { question }),
}

// ============ Search ============
export const searchApi = {
  search: (query: string, filters?: { types?: string[]; dateRange?: string }) =>
    postJson<SearchResponse>(apiUrl("/api/search"), { query, filters }),
  history: () => fetcher<{ searches: SearchHistoryItem[] }>(apiUrl("/api/search/history")),
  deleteHistory: (id: string) => deleteRequest(apiUrl(`/api/search/history/${id}`)),
  clearHistory: () => deleteRequest(apiUrl("/api/search/history")),
}

// ============ Conversations ============
export const conversationsApi = {
  list: (params?: { search?: string; includeArchived?: boolean; limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.search) query.set("search", params.search)
    if (params?.includeArchived) query.set("include_archived", "true")
    if (params?.limit) query.set("limit", String(params.limit))
    if (params?.offset) query.set("offset", String(params.offset))
    const qs = query.toString()
    return fetcher<{ conversations: Conversation[] }>(apiUrl(`/api/conversations${qs ? `?${qs}` : ""}`))
  },
  get: (id: string) => fetcher<Conversation>(apiUrl(`/api/conversations/${id}`)),
  create: (data: { title?: string }) => postJson<Conversation>(apiUrl("/api/conversations"), { surface: "web", ...data }),
  update: (id: string, data: { title?: string }) => patchJson<Conversation>(apiUrl(`/api/conversations/${id}`), data),
  archive: (id: string) => postJson<Conversation>(apiUrl(`/api/conversations/${id}/archive`), {}),
  unarchive: (id: string) => postJson<Conversation>(apiUrl(`/api/conversations/${id}/unarchive`), {}),
  pin: (id: string) => postJson<Conversation>(apiUrl(`/api/conversations/${id}/pin`), {}),
  unpin: (id: string) => postJson<Conversation>(apiUrl(`/api/conversations/${id}/unpin`), {}),
  delete: (id: string) => deleteRequest(apiUrl(`/api/conversations/${id}`)),
  bulkDelete: (ids: string[]) => postNoContent(apiUrl("/api/conversations/bulk-delete"), { ids }),
  getMessages: (id: string, params?: { limit?: number }) => {
    const query = new URLSearchParams()
    if (params?.limit != null) query.set("limit", String(params.limit))
    const qs = query.toString()
    return fetcher<{ messages: ConversationMessage[]; has_more?: boolean; limit?: number }>(
      apiUrl(`/api/conversations/${id}/messages${qs ? `?${qs}` : ""}`),
    )
  },
  appendMessages: (id: string, messages: Array<{ role: "user" | "assistant"; content: string; tool_calls?: unknown[] }>) =>
    postJson<{ messages: ConversationMessage[] }>(apiUrl(`/api/conversations/${id}/messages`), { messages }),
  listSavedQuestions: (limit = 50) =>
    fetcher<{
      saved_questions: Array<{
        id: string
        org_id: string
        user_id: string
        conversation_id: string | null
        message_id: string | null
        question_text: string
        created_at: string
      }>
    }>(apiUrl(`/api/conversations/saved-questions?limit=${limit}`)),
  saveQuestion: (data: { question_text: string; conversation_id?: string | null; message_id?: string | null }) =>
    postJson<{
      id: string
      org_id: string
      user_id: string
      conversation_id: string | null
      message_id: string | null
      question_text: string
      created_at: string
    }>(apiUrl("/api/conversations/saved-questions"), data),
  deleteSavedQuestion: (id: string) => deleteRequest(apiUrl(`/api/conversations/saved-questions/${id}`)),
}

export const assistantApi = {
  dailyBriefing: () =>
    fetcher<{
      greeting: string
      bullets: Array<string | { id?: string; text: string; href?: string; tone?: "error" | "success" | "warning" }>
      suggestions: string[]
    }>(apiUrl("/api/assistant/daily-briefing")),
  orgContext: () =>
    fetcher<{
      counts: { agents: number; workflows: number; connectors: number }
      agents: Array<{ id: string; name: string }>
      workflows: Array<{ id: string; name: string }>
      connectors: Array<{ id: string; name: string; type?: string }>
    }>(apiUrl("/api/assistant/org-context")),
  getPreferences: () =>
    fetcher<{ preferred_model?: string | null; preferred_mode?: string; preferred_persona?: string | null }>(
      apiUrl("/api/assistant/preferences"),
    ),
  updatePreferences: (data: { preferred_model?: string; preferred_mode?: string; preferred_persona?: string }) =>
    patchJson<{ preferred_model?: string | null; preferred_mode?: string; preferred_persona?: string | null }>(
      apiUrl("/api/assistant/preferences"),
      data,
    ),
  getConversationState: (conversationId: string) =>
    fetcher<{
      task_state: Record<string, unknown>
      execution_result?: {
        success?: boolean
        title?: string
        body?: string
        artifacts?: unknown[]
        structured?: Record<string, unknown>
        entity_id?: string
      } | null
    }>(apiUrl(`/api/assistant/conversation/${conversationId}/state`)),
  /** Approve the proposal `pendingActionId` (`task_state.pending_task.id`). Core refuses (409) a confirm for any other proposal. */
  executeConversationTask: (conversationId: string, pendingActionId?: string | null) =>
    postJson<{
      success: boolean
      message: string
      persisted_user_text?: string
      persisted_assistant_text?: string
      history_persisted?: boolean
      execution_result?: {
        success?: boolean
        entity_type?: string
        entity_id?: string
        connector_management_url?: string | null
        result_url?: string | null
        integration?: string | null
        title?: string
        body?: string
        task_label?: string
      }
      task_state?: Record<string, unknown>
    }>(apiUrl(`/api/assistant/conversation/${conversationId}/execute`), {
      confirm: true,
      ...(pendingActionId ? { pending_action_id: pendingActionId } : {}),
    }),
  submitFeedback: (data: {
    message_id: string
    helpful: boolean
    reason?: string
    corrected_answer?: string
  }) => postJson<{ status: string }>(apiUrl("/api/assistant/feedback"), data),
  businessSignals: (department?: string) =>
    fetcher<{ signals: Array<Record<string, unknown>>; collected_at?: string }>(
      apiUrl(`/api/assistant/business-signals${department ? `?department=${encodeURIComponent(department)}` : ""}`),
    ),
  businessSignalSourceAudit: (department?: string) =>
    fetcher<Record<string, unknown>>(
      apiUrl(
        `/api/assistant/business-signals/source-audit${department ? `?department=${encodeURIComponent(department)}` : ""}`,
      ),
    ),
  businessSignalPriorities: (params?: { department?: string; limit?: number }) => {
    const search = new URLSearchParams()
    if (params?.department) search.set("department", params.department)
    if (params?.limit != null) search.set("limit", String(params.limit))
    const qs = search.toString()
    return fetcher<Record<string, unknown>>(
      apiUrl(`/api/assistant/business-signals/priorities${qs ? `?${qs}` : ""}`),
    )
  },
  advisorBrief: (params?: { department?: string; query?: string }) => {
    const search = new URLSearchParams()
    if (params?.department) search.set("department", params.department)
    if (params?.query) search.set("query", params.query)
    const qs = search.toString()
    return fetcher<Record<string, unknown>>(
      apiUrl(`/api/assistant/advisor-brief${qs ? `?${qs}` : ""}`),
    )
  },
  executiveAdvisorBrief: () =>
    fetcher<Record<string, unknown>>(apiUrl("/api/assistant/advisor-brief/executive")),
  recommendationFeedback: (data: { recommendation_id: string; accepted: boolean; department?: string }) =>
    postJson<{ status: string }>(apiUrl("/api/assistant/recommendation-feedback"), data),
}

// ============ Training ============
export type ExternalDatasetProviderSummary = {
  id: string
  label: string
  capabilities: string[]
  auth: string
  materialization: string
  notes: string
}

export type ExternalDatasetSummary = {
  provider: string
  dataset_id: string
  name: string
  author?: string | null
  description?: string | null
  tags: string[]
  downloads?: number | null
  likes?: number | null
  private: boolean
  gated: boolean
  reference_url: string
}

export const trainingApi = {
  listExternalDatasetProviders: () =>
    fetcher<{
      providers: ExternalDatasetProviderSummary[]
      count: number
      mutation: false
      materialization: "explicit_only"
    }>(apiUrl("/api/training/external-datasets/providers")),
  searchExternalDatasets: (provider: string, query: string, limit = 20) => {
    const params = new URLSearchParams({
      provider,
      q: query,
      limit: String(limit),
    })
    return fetcher<{
      provider: string
      query: string
      datasets: ExternalDatasetSummary[]
      count: number
      mutation: false
    }>(apiUrl(`/api/training/external-datasets/search?${params.toString()}`))
  },
  inspectExternalDataset: (provider: string, datasetId: string) => {
    const params = new URLSearchParams({ provider, datasetId })
    return fetcher<{
      provider: string
      dataset: ExternalDatasetSummary & {
        cardData?: Record<string, unknown>
        files?: Array<{ path: string }>
        fileCount?: number
        materialized: false
        materializationAllowed: boolean
        truthRule: string
      }
      mutation: false
      materialized: false
    }>(apiUrl(`/api/training/external-datasets/inspect?${params.toString()}`))
  },

  listExternalDatasetReferences: (target?: { targetType?: string; targetId?: string }) => {
    const params = new URLSearchParams()
    if (target?.targetType) params.set("targetType", target.targetType)
    if (target?.targetId) params.set("targetId", target.targetId)
    const query = params.toString()
    return fetcher<{
      references: Array<{
        id: string
        provider: string
        external_dataset_id: string
        purpose: string
        target_type: string
        target_id: string
        access_mode: "reference" | "sample" | "index"
        provider_metadata: Record<string, unknown>
        created_at?: string
      }>
      count: number
    }>(apiUrl(`/api/training/external-datasets/references${query ? `?${query}` : ""}`))
  },
  createExternalDatasetReference: (data: {
    provider: string
    datasetId: string
    purpose: "reference" | "benchmark" | "runtime_retrieval" | "rag" | "evaluation" | "testing" | "fine_tuning" | "training" | "synthetic" | "agent_benchmarking"
    targetType: "agent" | "model" | "department" | "evaluation" | "play" | "workflow"
    targetId: string
    accessMode?: "reference" | "sample" | "index"
    metadata?: Record<string, unknown>
  }) =>
    postJson<Record<string, unknown>>(
      apiUrl("/api/training/external-datasets/references"),
      data,
    ),
  deleteExternalDatasetReference: (referenceId: string) =>
    deleteRequest(apiUrl(`/api/training/external-datasets/references/${referenceId}`)),

  // Datasets
  listDatasets: () => fetcher<TrainingDatasetListResponse>(apiUrl("/api/training/datasets")),
  getDataset: (id: string) => fetcher<TrainingDataset>(apiUrl(`/api/training/datasets/${id}`)),
  createDataset: (data: { name: string; type: TrainingDatasetType; description?: string }) =>
    postJson<TrainingDataset>(apiUrl("/api/training/datasets"), data),
  deleteDataset: (id: string) => deleteRequest(apiUrl(`/api/training/datasets/${id}`)),
  uploadRecords: (datasetId: string, records: { input: string; expected_output: string }[]) =>
    postJson<{ added: number }>(apiUrl(`/api/training/datasets/${datasetId}/records`), { records }),
  importDocuments: (datasetId: string, documents: { title?: string; content: string }[]) =>
    postJson<{ added: number }>(apiUrl(`/api/training/datasets/${datasetId}/import-documents`), {
      documents,
    }),
  importFeedback: (datasetId: string, limit = 50) =>
    postJson<{ added: number; available?: number }>(
      apiUrl(`/api/training/datasets/${datasetId}/import-feedback?limit=${limit}`),
      {},
    ),

  // Jobs
  listJobs: () => fetcher<TrainingJobListResponse>(apiUrl("/api/training/jobs")),
  getJob: (id: string) => fetcher<TrainingJob>(apiUrl(`/api/training/jobs/${id}`)),
  createJob: (datasetId: string, modelBase: string) =>
    postJson<TrainingJob>(apiUrl("/api/training/jobs"), { dataset_id: datasetId, model_base: modelBase }),
  cancelJob: (id: string) => postJson<void>(apiUrl(`/api/training/jobs/${id}/cancel`), {}),

  // Instructions
  listInstructions: () => fetcher<CustomInstructionListResponse>(apiUrl("/api/training/instructions")),
  getInstruction: (id: string) => fetcher<CustomInstruction>(apiUrl(`/api/training/instructions/${id}`)),
  createInstruction: (data: {
    name: string
    content: string
    agent_id?: string
    kind?: CustomInstructionKind
    department?: string | null
    is_active?: boolean
  }) =>
    postJson<CustomInstruction>(apiUrl("/api/training/instructions"), data),
  updateInstruction: (id: string, data: Partial<CustomInstruction>) =>
    patchJson<CustomInstruction>(apiUrl(`/api/training/instructions/${id}`), data),
  deleteInstruction: (id: string) => deleteRequest(apiUrl(`/api/training/instructions/${id}`)),
  toggleInstruction: (id: string, isActive: boolean) =>
    patchJson<CustomInstruction>(apiUrl(`/api/training/instructions/${id}`), { is_active: isActive }),

  // Fine-tuned model → agent runtime (STA-99)
  listWorkflowAgents: () => fetcher<WorkflowAgentListResponse>(apiUrl("/api/training/workflow-agents")),
  listFineTunedModels: () => fetcher<FineTunedModelListResponse>(apiUrl("/api/training/fine-tuned-models")),
  getAgentFineTunedModel: (agentId: string) =>
    fetcher<AgentFineTunedModelAssignment>(apiUrl(`/api/training/agents/${agentId}/fine-tuned-model`)),
  assignAgentFineTunedModel: (agentId: string, trainedModelId: string | null) =>
    putJson<AgentFineTunedModelAssignment>(apiUrl(`/api/training/agents/${agentId}/fine-tuned-model`), {
      trainedModelId,
    }),
}

function normalizeMlModel(raw: Record<string, unknown>): MlModelSummary {
  return {
    id: String(raw.id ?? ""),
    name: String(raw.name ?? "Model"),
    description: (raw.description as string | null | undefined) ?? null,
    modelType: String(raw.model_type ?? raw.modelType ?? "classifier") as MlModelType,
    status: String(raw.status ?? "draft") as MlModelSummary["status"],
    currentVersion: Number(raw.current_version ?? raw.currentVersion ?? 0),
    deployedVersion: (raw.deployed_version ?? raw.deployedVersion) as number | null | undefined,
    datasetId: (raw.dataset_id ?? raw.datasetId) as string | null | undefined,
    baseModel: (raw.base_model ?? raw.baseModel) as string | null | undefined,
    createdAt: (raw.created_at ?? raw.createdAt) as string | undefined,
    updatedAt: (raw.updated_at ?? raw.updatedAt) as string | undefined,
  }
}

// ============ ML model registry ============
export const mlModelsApi = {
  list: (params?: { modelType?: MlModelType; status?: string }) => {
    const query = new URLSearchParams()
    if (params?.modelType) query.set("model_type", params.modelType)
    if (params?.status) query.set("status", params.status)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<MlModelListResponse>(apiUrl(`/api/ml/models${suffix}`)).then((res) => ({
      models: (res.models ?? []).map((m) =>
        normalizeMlModel(m as unknown as Record<string, unknown>)
      ),
    }))
  },
  get: async (id: string): Promise<MlModelDetail> => {
    const raw = await fetcher<Record<string, unknown>>(apiUrl(`/api/ml/models/${id}`))
    const versions = Array.isArray(raw.versions)
      ? raw.versions.map((v) => {
          const row = v as Record<string, unknown>
          return {
            version: Number(row.version ?? 0),
            metrics: (row.metrics as Record<string, unknown> | undefined) ?? undefined,
            artifactSizeBytes: (row.artifact_size_bytes ?? row.artifactSizeBytes) as number | null | undefined,
            createdAt: (row.created_at ?? row.createdAt) as string | undefined,
          }
        })
      : []
    return {
      ...normalizeMlModel(raw),
      taskType: (raw.task_type ?? raw.taskType) as string | null | undefined,
      versions,
    }
  },
  create: (data: CreateMlModelRequest) =>
    postJson<{ id: string; name: string; model_type: string; status: string }>(
      apiUrl("/api/ml/models"),
      data
    ),
  deploy: (id: string, version?: number) =>
    postJson<{ ok: boolean; deployed_version?: number | null }>(apiUrl(`/api/ml/models/${id}/deploy`), {
      version: version ?? null,
    }),
  predict: async (id: string, data: MlPredictRequest): Promise<MlPredictResponse> => {
    const raw = await postJson<Record<string, unknown>>(apiUrl(`/api/ml/models/${id}/predict`), {
      inputs: data.inputs,
      version: data.version ?? null,
      return_probabilities: data.return_probabilities ?? false,
    })
    return {
      modelId: String(raw.model_id ?? raw.modelId ?? id),
      version: Number(raw.version ?? 0),
      predictions: (raw.predictions as unknown[]) ?? [],
      probabilities: (raw.probabilities as Record<string, number>[] | null | undefined) ?? null,
      latencyMs: Number(raw.latency_ms ?? raw.latencyMs ?? 0),
    }
  },
}

// ============ Audit ============
export const auditApi = {
  list: (filters?: {
    user_id?: string
    entity_type?: string
    action?: string
    from?: string
    to?: string
    limit?: number
    offset?: number
  }) => {
    const params = new URLSearchParams()
    if (filters) {
      Object.entries(filters).forEach(([key, value]) => {
        if (value !== undefined) params.set(key, String(value))
      })
    }
    const query = params.toString()
    return fetcher<AuditListResponse>(apiUrl(`/api/audit${query ? `?${query}` : ""}`))
  },
  get: (id: string) => fetcher<AuditLog>(apiUrl(`/api/audit/${id}`)),
  summary: (range?: string) =>
    fetcher<AuditSummary>(apiUrl(`/api/audit/summary${range ? `?range=${range}` : ""}`)),
  export: async (format: "csv" | "json", from?: string, to?: string) => {
    const params = new URLSearchParams({ format })
    if (from) params.set("from", from)
    if (to) params.set("to", to)
    return apiFetch(apiUrl(`/api/audit/export?${params.toString()}`))
  },
}

// ============ Billing ============
/** Which discount the backend applied to a checkout (see lib/promotions.ts). */
export type CheckoutDiscountFields = {
  discount_source?: "founder_offer" | "promotion_code" | "stripe_field" | "none"
  promotion_code?: string
  discount_summary?: string
  promotion_code_ignored?: boolean
  notice?: string | null
}

export const billingApi = {
  overview: () => fetcher<BillingOverview>(apiUrl("/api/billing")),
  status: () =>
    fetcher<{
      billingStatus: string
      planCode?: string
      canAccessApp?: boolean
      requiresUpgrade?: boolean
      upgradeReason?: string | null
      trialEndsAt?: string | null
      currentPeriodEnd?: string | null
      cancelAtPeriodEnd?: boolean
      planUnitAmountCents?: number | null
      planBillingInterval?: string | null
      plan?: {
        code?: string
        workflow_runs_included?: number
        ai_credits_included?: number
        [key: string]: unknown
      }
      usage?: {
        aiCredits?: { used?: number; included?: number; remaining?: number }
        workflowRuns?: { used?: number; included?: number; remaining?: number }
      }
      period?: { start?: string; end?: string }
    }>(apiUrl("/api/billing/status")),
  createCheckoutSession: (priceId: string, quantity?: number) =>
    postJson<{ checkout_url: string }>(apiUrl("/api/billing/checkout"), {
      price_id: priceId,
      quantity,
    }),
  createCheckoutForPlan: (
    planCode: string,
    billingInterval: "monthly" | "annual" = "monthly",
    promotionCode?: string | null,
  ) =>
    postJson<{ checkout_url: string } & CheckoutDiscountFields>(apiUrl("/api/billing/checkout"), {
      plan_code: planCode,
      billing_interval: billingInterval,
      ...(promotionCode ? { promotion_code: promotionCode } : {}),
    }),
  createSubscriptionForPlan: (
    planCode: string,
    billingInterval: "monthly" | "annual" = "monthly",
    promotionCode?: string | null,
  ) =>
    postJson<{
      client_secret: string
      subscription_id: string
      customer_id: string
      subscription_status?: string
    } & CheckoutDiscountFields>(apiUrl("/api/billing/subscribe"), {
      plan_code: planCode,
      billing_interval: billingInterval,
      ...(promotionCode ? { promotion_code: promotionCode } : {}),
    }),
  createPortalSession: () =>
    postJson<{ portal_url: string }>(apiUrl("/api/billing/portal"), {}),
  updateSeats: (quantity: number) =>
    postJson<{ subscription: Subscription; prorated_amount?: number }>(
      apiUrl("/api/billing/seats"),
      { quantity }
    ),
  cancelSubscription: (atPeriodEnd?: boolean) =>
    postJson<Subscription>(apiUrl("/api/billing/cancel"), { at_period_end: atPeriodEnd ?? true }),
  reactivateSubscription: () =>
    postJson<Subscription>(apiUrl("/api/billing/reactivate"), {}),
  listInvoices: () => fetcher<{ invoices: Invoice[] }>(apiUrl("/api/billing/invoices")),
  downloadInvoice: (invoiceId: string) =>
    apiFetch(apiUrl(`/api/billing/invoices/${invoiceId}/pdf`)),
  createVoiceMinutesTopUp: (minutes: 60 | 300 | 1200) =>
    postJson<{
      checkout_url: string
      session_id: string
      minutes: number
      amount_cents: number
      rate_cents_per_minute: number
      topup_event_id?: string
    }>(apiUrl("/api/billing/top-up/voice-minutes"), { minutes }),
}



export type PlayReadinessSummary = {
  play_key: string
  dependency_status: "AVAILABLE" | "PARTIAL" | "MISSING" | "EXTERNAL_CONNECTION_REQUIRED"
  observe_ready: boolean
  recommend_ready: boolean
  act_with_approval_ready: boolean
  act_within_policy_ready: boolean
  blockers: string[]
}

export type PlayListItem = {
  play: {
    key: string
    name: string
    version: string
    objective: string
    executable: boolean
    executionAuthority: string
    /** Outcome Pack department ("" for cross-department platform Plays). */
    department?: string
    required_connector_groups?: string[][]
  }
  readiness: PlayReadinessSummary
  workflowBindings: Array<{
    workflowId: string
    name?: string | null
    status?: string | null
    stage?: string | null
  }>
  workflowBindingCount: number
  /** The authority this org switched on; null until the Play is set up. */
  installation?: PlayInstallation | null
}

export type PlayOperatingMode = "OBSERVE" | "RECOMMEND" | "ACT WITH APPROVAL" | "ACT WITHIN POLICY"

export type PlayInstallation = {
  id: string
  playKey: string
  playVersion: string
  operatingMode: PlayOperatingMode
  status: string
  goalId?: string | null
  updatedAt?: string | null
}

export type PlayImpactMetric = { metricKey: string; value: number; unit?: string | null; currency?: string | null }
export type PlayImpactItem = { playKey: string; verifiedSuccessCount: number; verifiedFailureCount: number; pendingVerificationCount: number; actionedCount: number; verifiedMetrics: PlayImpactMetric[]; latestResultAt?: string | null }
export type PlayImpactSummary = { plays: PlayImpactItem[]; verifiedResultCount: number; pendingVerificationCount: number; verifiedMetrics: PlayImpactMetric[]; truthRule: string; range?: string | null }

/** Ranges the business metric and Play impact endpoints accept. */
export type BusinessMetricRange = "7d" | "30d" | "90d" | "365d" | "all"

export type BusinessMetricDefinition = {
  metricKey: string
  label: string
  description: string
  department: string
  departments: string[]
  kind: "business" | "funnel" | "operational"
  unit: "count" | "currency" | "ratio" | "percent" | "minutes" | "hours" | "days" | "position" | "score" | "credits"
  direction: "up" | "down"
  sourceSystem: string | null
  sourceRecordType: string | null
  verificationMethod: string | null
  aggregation: "count" | "sum" | "ratio" | "avg"
  numerator: string | null
  denominator: string | null
  owner: "platform" | "org"
  packs: string[]
  verifiable: boolean
}

export type BusinessMetricCatalog = {
  metrics: BusinessMetricDefinition[]
  departments: Array<{ id: string; label: string }>
}

export type BusinessMetricStatus = "verified" | "no_verified_evidence" | "not_defined" | "insufficient_data"

export type BusinessMetricValue = {
  metricKey: string
  value: number | null
  unit: BusinessMetricDefinition["unit"]
  currency: string | null
  status: BusinessMetricStatus
  reason: string | null
  verifiedResultCount: number
  assistedResultCount: number
  latestVerifiedAt: string | null
}

export type BusinessMetricValues = {
  range: BusinessMetricRange
  metrics: BusinessMetricValue[]
  truthRule: string
}

export type BusinessMetricContribution = {
  outcomeId: string
  playKey: string
  value: number | null
  unit: BusinessMetricDefinition["unit"] | null
  currency: string | null
  attributionType: string | null
  attributionWeight: number | null
  countedInTotal: boolean
  sourceRecords: Array<{ system?: string; record_type?: string; record_id?: string }>
  verificationMethod: string | null
  verifiedAt: string | null
  evidenceHref: string | null
}

export type BusinessMetricEvidence = BusinessMetricValue & {
  range: BusinessMetricRange
  contributions: BusinessMetricContribution[]
  exceptions: Array<{ outcomeId: string | null; kind: string; message: string; playKey?: string }>
}

export type InstalledDashboardPack = {
  installationId: string
  assetId: string | null
  templateId: string | null
  title: string | null
  department: string | null
  installedAt: string | null
}

/** Dashboard templates published by Outcome Packs (GET /api/dashboard-templates). */
export type DashboardTemplate = {
  templateId: string
  name: string
  department: string
  packId: string
  sections: Array<{ title: string; kpiKeys: string[] }>
  systemHealthKpis: string[]
  installed: boolean
}

export const playsApi = {
  list: (workspaceScope?: RequestWorkspaceScope) =>
    fetcher<{
      plays: PlayListItem[]
      count: number
      executionAuthority: string
      policyNote: string
    }>(apiUrl("/api/plays"), { workspaceScope }),
  impact: (range?: BusinessMetricRange, workspaceScope?: RequestWorkspaceScope) =>
    fetcher<PlayImpactSummary>(apiUrl(`/api/plays/impact${range ? `?range=${range}` : ""}`), { workspaceScope }),
  /** A Play's own result history (Play-scoped). Never a goal's attribution: that is CR-3 `linkedRecords`. */
  outcomes: (playKey: string, opts?: { limit?: number; workspaceScope?: RequestWorkspaceScope }) =>
    fetcher<{ playKey: string; outcomes: Array<Record<string, unknown>>; count: number; truthRule: string }>(
      apiUrl(`/api/plays/${encodeURIComponent(playKey)}/outcomes${opts?.limit ? `?limit=${Math.min(200, Math.max(1, Math.floor(opts.limit)))}` : ""}`),
      { workspaceScope: opts?.workspaceScope },
    ),
}

// ============ Objectives (objective-first plans on verified metrics) ============
export type ObjectiveResearchControl = {
  kind: "confirm_target" | "enable_continuation"
  objectiveId: string
  revisionId: string
  evidenceFingerprint: string
  target: { value: number; currency: string; window: { kind: string; timezone: string; start: string; end: string } }
  executionAuthorized: false
}

export type ObjectiveStrategyProposal = {
  revisionId: string
  fingerprint: string
  steps: {
    playKey: string
    name?: string
    status: string
    capabilityVendors: Record<string, string>
    capabilityActions: Record<string, string>
    approvals: { capability: string; approval: string }[]
  }[]
  changes: { playKey?: string; change: string }[]
  executionAuthorized: false
}

export type ObjectivePlayChoice = { revisionId: string; playKey: string; decisionId: string }

export type ObjectiveProgress = {
  /** The record and new value a person confirmed for the plan shown. Left out until one is confirmed. */
  confirmedInput?: { playKey: string | null; action: string | null; ticketId: number; status: number }
  singlePlayDecisions?: Record<string, string>
  strategyReviewRequired?: boolean
  revisionId?: string | null
  researchControl?: ObjectiveResearchControl
  objectiveId: string
  statement: string
  status: string
  metricKey: string
  target: number | null
  period: string
  current: number | null
  currentStatus: BusinessMetricStatus | "scope_not_verified" | "not_started" | "dated_measurement_unavailable" | null
  measurementScope?: string
  targetWindow?: { kind: string; timezone: string; start: string; end: string }
  supportingMetricScope?: string
  primaryMeasurement?: { value: number | null; status: string | null; currency: string | null; scope: string | null; window: ObjectiveProgress["targetWindow"] | null; supportingMetricsAreTargetEvidence: boolean; executionAuthorized: false }
  researchLifecycle?: { status: string; revisionId?: string; executionAuthorized: false; targetChangedAutomatically: false }
  remaining: number | null
  metrics: BusinessMetricValue[]
  attributedToObjective: Record<string, number>
  attributedCurrencies?: Record<string, string>
  attributionUnavailable?: Record<string, string>
  currentCurrency?: string | null
  targetCurrency?: string | null
  /** Actions that still owe at least one required measurement (Core 3974b89fe). A per-action rollup. */
  actionsAwaitingVerification: number
  /** Core 3974b89fe: required measurements with no decision yet. Missing on an older Core. */
  measurementsAwaitingVerification?: number
  /** Core 3974b89fe: measurements whose window closed with no credit. Final. Missing on an older Core. */
  measurementsClosedWithoutCredit?: number
  plan: Array<{ playKey: string; name: string; why: string; status: string; movesPrimary: boolean; measurementEligibility?: "advisory" | "supporting" | "receipt_required"; capabilityActions?: Record<string, string> }>
  planHistory: Array<{ revision: number | null; reason: string | null; explanation?: string }>
  truthRule: string
  /**
   * CR-3. Core says how complete the verified totals above are. Missing means an older Core:
   * treat it as "unavailable", never as a complete or zero total.
   */
  attributionStatus?: ObjectiveAttributionStatus
  /** CR-3. Runs Core itself linked to this goal, in this workspace and environment. */
  linkedRecords?: ObjectiveLinkedRecords
}

export type ObjectiveAttributionStatus = "available" | "partial" | "unavailable"

/** One receipt-attested result of a run. It carries no value: values are only Core's per-metric totals. */
export type ObjectiveVerifiedEffect = {
  outcomeId: string
  receiptId: string
  verifiedAt: string
  result: "success" | "failure"
}

export type ObjectiveLinkedRun = {
  playKey?: string | null
  /** The saved plan this run was started from. A saved plan starts once. */
  planRevisionId?: string | null
  /** Waiting for an approval that can no longer start it: the goal's plan changed after it was made. */
  planChanged?: boolean
  runId: string
  playRunId: string
  status: string | null
  /** What a run stored as "running" is doing when it isn't carrying out a step. */
  stage?: "queued" | "waiting_on_app" | "verifying"
  approvalStatus: string | null
  approvals: Array<{ approvalId: string; status: "approved" | "rejected" | "pending" }>
  approvalsTruncated: boolean
  /** While the run waits: whether Core would let the signed-in person approve it. `null` or absent: not known. */
  viewerCanApprove?: boolean | null
  /** `null`: Core has no durable proof for this run (unknown, not a failure). */
  verifiedOutcomes: ObjectiveVerifiedEffect[] | null
  /** Why a run stopped short, when Core knows. The message is shown as written: Chat and Voice say the same words. */
  stopReason?: { reason: "connector_unavailable" | "connector_not_connected" | "change_unconfirmed" | "partly_done" | "change_made"; message: string } | null
}

/** The newest 50 linked runs at most. `truncated`: older runs exist and are not listed. No cursor. */
export type ObjectiveLinkedRecords = {
  status: "available" | "unavailable"
  runs: ObjectiveLinkedRun[]
  truncated: boolean
}

export type ObjectivePeriod = "week" | "month" | "quarter" | "year"

/** POST /api/goals/objectives/resolve/{goalId}: read-only. A preview is not a promotion. */
export type ObjectiveResolution =
  | { status: "resolved"; objectiveId: string }
  | { status: "preview"; objectiveId: null; legacyGoalId: string; brief: Record<string, unknown> }
  | { status: "clarification_required"; objectiveId: null; legacyGoalId: string; summary?: string; brief?: Record<string, unknown> }

export type ObjectivePromotionRequest = {
  /** The legacy goal's `updatedAt` when the person reviewed it. A different value is a 409. */
  expectedUpdatedAt: string
  metricKey: string
  target: number
  period: ObjectivePeriod
  confirmed: true
}

/** The goal keeps its id. `resolved`: the same request had already promoted it. */
export type ObjectivePromotion = { objectiveId: string; status: "promoted" | "resolved" }

/**
 * CR-7 step states. A confirmed retry of the same attempt answers `existing_execution` with the
 * original run, and the steps after it `not_replayed`; nothing new starts. The guarantee is scoped
 * to this person: another person's attempt is not deduplicated.
 */
export type ObjectiveStepState =
  | "runnable"
  | "started"
  | "existing_execution"
  | "not_replayed"
  | "not_started"
  | "needs_setup"
  | "needs_action_mode"
  | "clarification_required"
  | "needs_member_input"

export type ObjectiveExecutionStep = {
  playKey?: string
  name?: string
  state: ObjectiveStepState | string
  playRunId?: string
  runStatus?: string
  reason?: { code?: string; message?: string } | string | null
  missingInputs?: unknown
}

export type ObjectiveExecution = { objectiveId: string; started: string[]; steps: ObjectiveExecutionStep[] }

const objectivePath = (id: string, tail = "") => apiUrl(`/api/goals/objectives/${encodeURIComponent(id)}${tail}`)

/**
 * Every call takes the workspace it was loaded in. A write is never re-aimed at whatever
 * workspace is selected when it is sent (see `mayRecoverWorkspaceRequest`).
 */
export const objectivesApi = {
  progress: (objectiveId: string, workspaceScope?: RequestWorkspaceScope) =>
    fetcher<ObjectiveProgress>(objectivePath(objectiveId, "/progress"), { workspaceScope }),
  /** Read-only: what Core would measure and the options it found. Saves and starts nothing. */
  preview: (statement: string, workspaceScope: RequestWorkspaceScope) =>
    postJson<Record<string, unknown>>(apiUrl("/api/goals/objectives/plan"), { statement }, workspaceScope),
  /** Saves the goal and its plan. The person confirmed how a result counts; nothing starts. */
  create: (statement: string, workspaceScope: RequestWorkspaceScope) =>
    postJson<{ objectiveId: string }>(apiUrl("/api/goals/objectives"), { statement, definitionConfirmed: true }, workspaceScope),
  /** Core re-reads the ticket before it accepts one. `clarification_required`: nothing was saved. */
  confirmTicket: (
    objectiveId: string,
    body: { revisionId: string; playKey: string; connectorId: string; ticketId: number; targetStatus: number },
    workspaceScope: RequestWorkspaceScope,
  ) =>
    postJson<{ status: string; revisionId?: string; reason?: string }>(
      objectivePath(objectiveId, "/inputs/confirm"),
      { ...body, action: "freshservice.tickets.update_status", confirmed: true },
      workspaceScope,
    ),
  resolve: (
    goalId: string,
    body: { metricKey?: string; target?: number; period?: ObjectivePeriod },
    workspaceScope: RequestWorkspaceScope,
  ) => postJson<ObjectiveResolution>(apiUrl(`/api/goals/objectives/resolve/${encodeURIComponent(goalId)}`), body, workspaceScope),
  promote: (goalId: string, body: ObjectivePromotionRequest, workspaceScope: RequestWorkspaceScope) =>
    postJson<ObjectivePromotion>(apiUrl(`/api/goals/objectives/promote/${encodeURIComponent(goalId)}`), body, workspaceScope),
  confirmResearchTarget: (objectiveId: string, body: { revisionId: string; evidenceFingerprint: string; confirmed: true; definitionConfirmed: true }, workspaceScope: RequestWorkspaceScope) =>
    postJson<{ objectiveId: string; revisionId: string; executionAuthorized: false }>(objectivePath(objectiveId, "/research/confirm"), body, workspaceScope),
  enableResearchContinuation: (objectiveId: string, body: { revisionId: string; evidenceFingerprint: string; confirmed: true; continuation: "unattended" }, workspaceScope: RequestWorkspaceScope) =>
    postJson<{ objectiveId: string; revisionId: string; executionAuthorized: false }>(objectivePath(objectiveId, "/research/continuation"), body, workspaceScope),
  replan: (objectiveId: string, workspaceScope: RequestWorkspaceScope, review?: { revisionId: string; fingerprint: string; confirmed: true }) =>
    postJson<Record<string, unknown> & { objectiveId: string; changed?: boolean; revision?: number; strategyProposal?: ObjectiveStrategyProposal }>(
      objectivePath(objectiveId, "/replan"),
      review ? { review } : {},
      workspaceScope,
    ),
  /** `idempotencyKey` names one start attempt; send the same key only to retry that attempt. */
  execute: async (objectiveId: string, workspaceScope: RequestWorkspaceScope, idempotencyKey: string, choice?: ObjectivePlayChoice | { revisionId: string }) => {
    const response = await apiFetch(objectivePath(objectiveId, choice && "playKey" in choice ? "/execute-one" : "/execute"), {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(choice ?? {}),
      workspaceScope,
    })
    if (!response.ok) {
      const error = await response.json().catch(() => ({}))
      throw new ApiRequestError(extractErrorMessage(error) || `Request failed: ${response.status}`, response.status, error)
    }
    return (await response.json()) as ObjectiveExecution
  },
}

// ============ Business metrics (verified outcomes from source systems) ============
export const businessMetricsApi = {
  catalog: () => fetcher<BusinessMetricCatalog>(apiUrl("/api/metrics/business/catalog")),
  values: (range: BusinessMetricRange, metricKeys?: string[]) => {
    const query = new URLSearchParams({ range })
    if (metricKeys && metricKeys.length > 0) query.set("metric_keys", metricKeys.join(","))
    return fetcher<BusinessMetricValues>(apiUrl(`/api/metrics/business?${query.toString()}`))
  },
  evidence: (metricKey: string, range: BusinessMetricRange, limit = 100) =>
    fetcher<BusinessMetricEvidence>(
      apiUrl(
        `/api/metrics/business/${encodeURIComponent(metricKey)}/evidence?range=${range}&limit=${limit}`,
      ),
    ),
}

export const dashboardPacksApi = {
  installed: () =>
    fetcher<{ dashboardPacks: InstalledDashboardPack[] }>(
      apiUrl("/api/marketplace/dashboard-packs/installed"),
    ),
  templates: () => fetcher<{ templates: DashboardTemplate[] }>(apiUrl("/api/dashboard-templates")),
}

// ============ Metrics ============
export const metricsApi = {
  overview: (range?: string) =>
    fetcher<MetricsOverview>(apiUrl(`/api/metrics/overview${range ? `?range=${range}` : ""}`)),
  runs: (range?: string) =>
    fetcher<{ runVolume: Record<string, unknown>[]; latencyDistribution: Record<string, unknown>[] }>(
      apiUrl(`/api/metrics/runs${range ? `?range=${range}` : ""}`)
    ),
  insights: (range?: string) =>
    fetcher<{ insights: MetricInsight[] }>(apiUrl(`/api/metrics/insights${range ? `?range=${range}` : ""}`)),
  weeklyThroughput: () =>
    fetcher<{ weekStart: string; target: number; days: { day: string; records: number; target: number }[] }>(
      apiUrl("/api/metrics/weekly-throughput")
    ),
  exportCsv: (range?: string) =>
    apiFetch(apiUrl(`/api/metrics/export?format=csv${range ? `&range=${range}` : ""}`)),
  workflowStats: (workflowId: string) =>
    fetcher<{ runs: number; success_rate: number; avg_duration_ms: number }>(
      apiUrl(`/api/metrics/workflows/${workflowId}`)
    ),
}

// ============ Intelligence admin (v2 observability + v3 knowledge) ============
export type IntelligenceSnapshot = {
  queryVolume: {
    totalLogged: number
    distinctNormalized: number
    failedSearchCount: number
  }
  recentFailedSearches: Array<Record<string, unknown>>
  clusters: Array<Record<string, unknown>>
  glossary: Array<Record<string, unknown>>
  knowledgeGaps: Array<Record<string, unknown>>
  entityRelationships: Array<Record<string, unknown>>
}

export type IntelligenceLearningProgress = {
  queryRows: number
  queryRowsNeeded: number
  workflowRows: number
  workflowRowsNeeded: number
  clusteringRowsNeeded: number
  hasAnySnapshot: boolean
}

export type ResponseEvaluationRecord = {
  id: string
  messageId: string
  surface: string
  ragQualityScore: number | null
  userFeedback: "helpful" | "not_helpful" | null
  feedbackReason: string | null
  chunkOutcomeSummary: {
    chunksUsed: number
    avgReliability: number | null
    flaggedStaleSources: string[]
    retrievalLatencyMs: number | null
  } | null
  retrievalLatencyMs: number | null
  responseLatencyMs: number | null
  compositeScore: number | null
  evaluatedAt: string
}

export type IntelligenceEvaluationsResponse = {
  summary: {
    totalEvaluations: number
    pageCount: number
    helpfulCount: number
    notHelpfulCount: number
    avgCompositeScore: number | null
    avgRagQualityScore: number | null
    avgRetrievalLatencyMs: number | null
    avgResponseLatencyMs: number | null
  }
  compositeScoreWeights: {
    ragQualityScore: number
    userFeedback: number
    chunkReliabilityAvg: number
  }
  retrievalRanker: {
    trainingExamples: number
    minTrainingExamples: number
    isTrained: boolean
    isDeployed: boolean
    activeReliabilityWeight: number
    fallbackReliabilityWeight: number
    minLearnedWeight: number
    maxLearnedWeight: number
    usingLearnedWeight: boolean
    lastTrainedAt: string | null
    modelName: string
  }
  evaluations: ResponseEvaluationRecord[]
  pagination: {
    limit: number
    offset: number
    hasMore: boolean
  }
}

export type KnowledgeFabricPackQuality = {
  pack_id: string
  source_count: number
  active_source_count: number
  document_count: number
  chunk_count: number
  authoritative_source_count: number
  primary_source_count: number
  avg_authority_score: number | null
  avg_freshness_days: number | null
  jurisdictions_covered: string[]
  live_data_provider_count: number
  citation_coverage_pct: number | null
  license_verified_pct: number | null
  topic_coverage_pct: number | null
  topics_covered: string[]
  topics_missing: string[]
  gaps: string[]
  honesty: string
}

export type IntelligenceAbilityName =
  | "contextual"
  | "sentiment"
  | "causal"
  | "temporal"
  | "relational"
  | "adaptive"
  | "predictive"
export type IntelligenceAbilityMode = "conservative" | "balanced" | "proactive"
export type IntelligenceAbilitySetting = {
  mode: IntelligenceAbilityMode
  description: string
  behavior_wired?: boolean
  /** False when an admin turned the ability off (only abilities with can_turn_off). */
  enabled?: boolean
  can_turn_off?: boolean
}
export type IntelligenceOverviewReadiness = {
  tier: "insufficient" | "limited" | "cross_system_candidate"
  connector_count: number
  vendors: string[]
  fresh_connectors: string[]
  fresh_count: number
  coverage_verified: boolean
  comprehensive: boolean
  recommended_connector_count: number
  missing_evidence: string[]
}
export type IntelligenceOverviewSweep = {
  id: string
  status: string
  created_at?: string | null
  started_at?: string | null
  completed_at?: string | null
  error_code?: string | null
  results?: { progress?: { reading: string; done: number; total: number } } | null
}
export type BusinessMetric = {
  id: string
  area: string
  label: string
  value: number | null
  unit: "money" | "count" | "share" | (string & {})
  /** Empty when the app didn't name one. */
  currency: string | null
  period: string
  before: number | null
  change: number | null
  better: boolean | null
  meaning: string
  source: string
  confidence: "measured" | "partial"
}
export type BusinessFinding = {
  id: string
  areas: string[]
  kind: "risk" | "opportunity" | "strength" | "conflict"
  title: string
  detail: string
  why: string
  metrics: string[]
  records: Array<{ id?: string; name?: string; value?: string; date?: string; href?: string }>
  record_count: number
  sources: string[]
}
export type BusinessRecommendation = {
  id: string
  area: string
  title: string
  why_this_place: string
  why_it_matters: string
  finding_id: string
  goal: { text: string; baseline: number; target: number; unit: string; days: number; needs: string[] } | null
}
/** What "Analyze my business" found in the apps' own records. Owners and admins only. */
export type BusinessBriefing = {
  generated_at: string
  complete: boolean
  summary: string[]
  coverage: {
    areas: Array<{
      area: string
      label: string
      state: "checked" | "partly" | "couldnt_check" | "not_connected"
      apps: Array<{ app: string; label: string; state: string; records: number | null; reason: string | null }>
    }>
    connected_but_not_read: string[]
  }
  metrics: BusinessMetric[]
  findings: BusinessFinding[]
  recommendations: BusinessRecommendation[]
  no_action: string
  limits: string[]
}
export type IntelligenceOverviewResponse = {
  schema_version: string
  capabilities: Record<IntelligenceAbilityName, IntelligenceAbilitySetting>
  /** Null when the connected apps couldn't be read. */
  readiness: IntelligenceOverviewReadiness | null
  latest_sweep: IntelligenceOverviewSweep | null
  briefing?: BusinessBriefing | null
  advisory_only: boolean
  data_limitations: string[]
}

export const intelligenceApi = {
  snapshot: () => fetcher<IntelligenceSnapshot>(apiUrl("/api/admin/intelligence/snapshot")),
  knowledgeFabricQuality: () =>
    fetcher<{
      as_of: string
      honesty: string
      packs: KnowledgeFabricPackQuality[]
    }>(apiUrl("/api/knowledge-fabric/admin/quality")),
  heuristicRecommendations: () =>
    fetcher<{
      advisoryOnly: boolean
      actionsTaken: unknown[]
      recommendations: Array<{
        id: string
        kind: string
        title: string
        reason: string
        confidence: number
        priority: number
        advisoryOnly: boolean
        href: string
      }>
      count: number
      /** What couldn't be read while making these, such as "connected apps". */
      unavailable?: string[]
    }>(apiUrl("/api/intelligence/recommendations/heuristics")),
  dismissHeuristicRecommendation: (cardId: string) =>
    postJson<{ dismissed: boolean; cardId: string; advisoryOnly: boolean }>(
      apiUrl(`/api/intelligence/recommendations/heuristics/${encodeURIComponent(cardId)}/dismiss`),
      {},
    ),
  modelCatalog: () => fetcher<MlAdminCatalogResponse>(apiUrl("/api/intelligence/models/catalog")),
  learningProgress: () =>
    fetcher<IntelligenceLearningProgress>(apiUrl("/api/admin/intelligence/learning-progress")),
  evaluations: (params?: { limit?: number; offset?: number; sinceDays?: number }) => {
    const query = new URLSearchParams()
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    if (params?.sinceDays != null) query.set("sinceDays", String(params.sinceDays))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<IntelligenceEvaluationsResponse>(apiUrl(`/api/admin/intelligence/evaluations${suffix}`))
  },
  relationships: (params?: {
    entityType?: string
    entityId?: string
    includeArchived?: boolean
    limit?: number
  }) => {
    const query = new URLSearchParams()
    if (params?.entityType) query.set("entityType", params.entityType)
    if (params?.entityId) query.set("entityId", params.entityId)
    if (params?.includeArchived) query.set("includeArchived", "true")
    if (params?.limit != null) query.set("limit", String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<Record<string, unknown>>(apiUrl(`/api/admin/intelligence/relationships${suffix}`))
  },
  setRelationshipArchived: (relationshipId: string, archived: boolean) =>
    patchJson<{ ok?: boolean; error?: string; id?: string; archived?: boolean }>(
      apiUrl(`/api/admin/intelligence/relationships/${encodeURIComponent(relationshipId)}`),
      { archived },
    ),
  createRelationship: (data: {
    sourceEntityType: string
    sourceEntityId: string
    relationshipType: string
    targetEntityType: string
    targetEntityId: string
    confidence?: number
  }) =>
    postJson<{ relationship: Record<string, unknown>; orgId: string }>(
      apiUrl("/api/admin/intelligence/relationships"),
      data,
    ),
  knowledgeNodes: (params?: { nodeType?: string; limit?: number }) => {
    const query = new URLSearchParams()
    if (params?.nodeType) query.set("nodeType", params.nodeType)
    if (params?.limit != null) query.set("limit", String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<{
      nodes: Array<Record<string, unknown>>
      orgId: string
      validNodeTypes: string[]
      primaryNodeTypes: string[]
    }>(apiUrl(`/api/admin/intelligence/knowledge-nodes${suffix}`))
  },
  matchKnowledgeNodes: (params: { name: string; nodeType?: string; minScore?: number; limit?: number }) => {
    const query = new URLSearchParams()
    query.set("name", params.name)
    if (params.nodeType) query.set("nodeType", params.nodeType)
    if (params.minScore != null) query.set("minScore", String(params.minScore))
    if (params.limit != null) query.set("limit", String(params.limit))
    return fetcher<{
      matches: Array<Record<string, unknown>>
      orgId: string
      query: string
    }>(apiUrl(`/api/admin/intelligence/knowledge-nodes/match?${query.toString()}`))
  },
  createKnowledgeNode: (data: {
    nodeType: string
    name: string
    attributes?: Record<string, unknown>
  }) =>
    postJson<{ node: Record<string, unknown>; orgId: string }>(
      apiUrl("/api/admin/intelligence/knowledge-nodes"),
      data,
    ),
  updateKnowledgeNode: (
    nodeId: string,
    data: { nodeType?: string; name?: string; attributes?: Record<string, unknown> },
  ) =>
    patchJson<{ node: Record<string, unknown>; orgId: string }>(
      apiUrl(`/api/admin/intelligence/knowledge-nodes/${encodeURIComponent(nodeId)}`),
      data,
    ),
  deleteKnowledgeNode: (nodeId: string) =>
    deleteJson<{ ok: boolean; id: string; orgId: string }>(
      apiUrl(`/api/admin/intelligence/knowledge-nodes/${encodeURIComponent(nodeId)}`),
    ),
  knowledgeGraph: () =>
    fetcher<{
      entity_count: number
      relationship_count: number
      max_traversal_hops: number
      avg_relationship_confidence: number
      entity_types: string[]
      relationship_types: string[]
    }>(apiUrl("/api/admin/intelligence/knowledge-graph")),
  knowledgeGraphTraverse: (params: { entityType: string; entityId: string; maxHops?: number }) => {
    const query = new URLSearchParams()
    query.set("entityType", params.entityType)
    query.set("entityId", params.entityId)
    if (params.maxHops != null) query.set("maxHops", String(params.maxHops))
    return fetcher<{
      startEntityType: string
      startEntityId: string
      maxHopsRequested: number
      maxHopsCap: number
      paths: Array<{
        entityType: string
        entityId: string
        hopDepth: number
        confidence: number
        relationshipType: string
        pathSummary: string
      }>
      scope_note?: string
    }>(apiUrl(`/api/admin/intelligence/knowledge-graph/traverse?${query.toString()}`))
  },
  outcomes: (params?: { periodDays?: number }) => {
    const query = new URLSearchParams()
    if (params?.periodDays != null) query.set("periodDays", String(params.periodDays))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<IntelligenceOutcomesResponse & Record<string, unknown>>(
      apiUrl(`/api/admin/intelligence/outcomes${suffix}`),
    )
  },
  outcomeDelivery: () => fetcher<{
    status: "blocked" | "queued" | "idle"
    undelivered_count: number | null
    blockers: string[]
    handler_enabled: boolean
    handler_registered: boolean
    relay_enabled: boolean
    delivery_is_not_verified_learning: boolean
  }>(apiUrl("/api/admin/intelligence/outcomes/delivery")),
  intelligenceEvaluations: (params?: { periodDays?: number }) => {
    const query = new URLSearchParams()
    if (params?.periodDays != null) query.set("periodDays", String(params.periodDays))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<Record<string, unknown>>(apiUrl(`/api/admin/intelligence/evaluations/intelligence${suffix}`))
  },
  trainingReadiness: () =>
    fetcher<Record<string, unknown>>(apiUrl("/api/intelligence/training-readiness")),
  /**
   * Phase 2 (2026-09-11): real, org-scoped snapshot for the Intelligence Core
   * visualization. Every field is derived from live tables server-side; the
   * client must never fabricate a department entry or state that isn't present
   * in this response.
   */
  coreState: (params?: { windowHours?: number }) => {
    const query = new URLSearchParams()
    if (params?.windowHours != null) query.set("window_hours", String(params.windowHours))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<IntelligenceCoreStateResponse>(apiUrl(`/api/intelligence/core/state${suffix}`))
  },
  /** G1 — scoped VIEW over canonical Intelligence State (not a separate source of truth). */
  /** `refresh` skips the backend's short projection cache (used by "Analyze my business"). */
  pageContext: (params?: { windowHours?: number; activeLens?: string; refresh?: boolean }) => {
    const query = new URLSearchParams()
    if (params?.windowHours != null) query.set("window_hours", String(params.windowHours))
    if (params?.activeLens) query.set("active_lens", params.activeLens)
    if (params?.refresh) query.set("refresh", "true")
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<IntelligencePageContextResponse>(apiUrl(`/api/intelligence/page-context${suffix}`))
  },
  /** Tenant-scoped Overview contract: readiness, the seven ability settings and the sweep queue. */
  overview: () => fetcher<IntelligenceOverviewResponse>(apiUrl("/api/intelligence/overview")),
  updateOverviewProfile: (
    capabilities: Partial<Record<IntelligenceAbilityName, { mode: IntelligenceAbilityMode; enabled?: boolean }>>,
  ) =>
    patchJson<{ capabilities: Record<IntelligenceAbilityName, IntelligenceAbilitySetting>; saved: boolean }>(
      apiUrl("/api/intelligence/overview/profile"),
      { capabilities },
    ),
  requestOverviewSweep: () =>
    postJson<{ sweep: IntelligenceOverviewSweep; started: boolean; message: string }>(
      apiUrl("/api/intelligence/overview/sweeps"),
      {},
    ),
  churnRiskAdvisory: (params?: { limit?: number }) => {
    const query = new URLSearchParams()
    if (params?.limit != null) query.set("limit", String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<{
      recommendations: Array<Record<string, unknown>>
      gate: Record<string, unknown>
      trained: boolean
      advisory_only: boolean
    }>(apiUrl(`/api/intelligence/churn-risk/advisory${suffix}`))
  },
  upsertChurnRiskLabel: (body: {
    customer_id: string
    features: Record<string, number>
    churned?: boolean
    label_reason?: string
  }) => postJson<Record<string, unknown>>(apiUrl("/api/intelligence/churn-risk/labels"), body),
  banditStatus: () =>
    fetcher<Record<string, unknown>>(apiUrl("/api/admin/intelligence/learning/bandit-status")),
  memoryConflicts: () =>
    fetcher<Record<string, unknown>>(apiUrl("/api/admin/intelligence/learning/memory-conflicts")),
  learningLiveDashboard: () =>
    fetcher<Record<string, unknown>>(apiUrl("/api/admin/intelligence/learning/live-dashboard")),
  predictiveOpsDomain: (domain: string) =>
    fetcher<Record<string, unknown>>(
      apiUrl(`/api/admin/intelligence/predictive-ops/domain/${encodeURIComponent(domain)}`),
    ),
  routing: () => fetcher<Record<string, unknown>>(apiUrl("/api/admin/intelligence/routing")),
  simulations: () => fetcher<Record<string, unknown>>(apiUrl("/api/admin/intelligence/simulations")),
  trustSummary: (params?: { periodDays?: number }) => {
    const query = new URLSearchParams()
    if (params?.periodDays != null) query.set("periodDays", String(params.periodDays))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<Record<string, unknown>>(apiUrl(`/api/admin/intelligence/trust-summary${suffix}`))
  },
  businessImpact: () =>
    fetcher<{
      scopeNote: string
      /** Null when there is no outcome data yet (scoreLabel is then "insufficient_data"). */
      businessImpactScore: number | null
      scoreLabel: string
      pendingReviewCount: number
      pendingBusinessSignals: number
      poorOutcomeAgents: number
      avgOutcomeWinRate: number | null
      revenueRiskItems: Array<{
        id: string
        severity: string
        title: string
        summary: string
        explanation?: string
        source: string
        suggestionType: string
        status?: string
        createdAt?: string | null
      }>
      dimensions: {
        revenueRisk: number
        outcomeHealth: number
        operationalLoad: number
      }
    }>(apiUrl("/api/admin/intelligence/business-impact")),
  connectorWrites: (params?: { periodDays?: number }) => {
    const query = new URLSearchParams()
    if (params?.periodDays != null) query.set("periodDays", String(params.periodDays))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<{
      orgId?: string
      periodDays: number
      since?: string
      spikeThreshold?: { failedRate: number; minN: number }
      totalEvents?: number
      rowCount?: number
      spikeCount?: number
      hasSpike?: boolean
      spikes?: Array<{
        vendor: string
        action: string
        n: number
        failed: number
        failedRate: number
        topErrorCodes?: Array<{ code: string; count: number }>
      }>
      rows?: Array<{
        vendor: string
        action: string
        requested: number
        completed: number
        failed: number
        n: number
        successRate: number
        failedRate: number
        topErrorCodes?: Array<{ code: string; count: number }>
        spike?: boolean
      }>
    }>(apiUrl(`/api/admin/intelligence/connector-writes${suffix}`))
  },
  engineSettings: () =>
    fetcher<{
      validationEnabled: boolean
      rerankingEnabled: boolean
      confidenceThreshold: number
      maxChunks: number
      connectorTimeoutSeconds: number
      performanceMode: string
      standingInvestigatorsEnabled: boolean
    }>(apiUrl("/api/admin/intelligence/engine-settings")),
  updateEngineSettings: (data: {
    validation_enabled?: boolean
    reranking_enabled?: boolean
    confidence_threshold?: number
    max_chunks?: number
    connector_timeout_seconds?: number
    performance_mode?: string
    standing_investigators_enabled?: boolean
  }) =>
    patchJson<{
      validationEnabled: boolean
      rerankingEnabled: boolean
      confidenceThreshold: number
      maxChunks: number
      connectorTimeoutSeconds: number
      performanceMode: string
      standingInvestigatorsEnabled: boolean
    }>(apiUrl("/api/admin/intelligence/engine-settings"), data),
  performanceMode: () =>
    fetcher<{ mode: string }>(apiUrl("/api/admin/intelligence/performance-mode")),
  updatePerformanceMode: (data: { mode: string }) =>
    patchJson<{ mode: string }>(apiUrl("/api/admin/intelligence/performance-mode"), data),
  performance: (params?: { period?: "1h" | "24h" | "7d" }) => {
    const query = new URLSearchParams()
    if (params?.period) query.set("period", params.period)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<{
      period: string
      avgTotalResponseMs: number
      p50TotalResponseMs: number
      p95TotalResponseMs: number
      byStage: Record<string, { avgMs: number; p50Ms: number; p95Ms: number; count: number }>
      cacheHitRate: Record<string, number>
      timeoutRate: number
      avgCostPerAnswerUsd: number
      byTier: Record<string, { count: number; avgMs: number; avgCost: number }>
      sampleCount: number
      pipelineWaterfall?: {
        unifiedTurn: Array<{
          stage: string
          label: string
          avgMs: number
          p50Ms: number
          p95Ms: number
          count: number
        }>
        classical: Array<{
          stage: string
          label: string
          avgMs: number
          p50Ms: number
          p95Ms: number
          count: number
        }>
        hasUnifiedTurnData: boolean
        hasClassicalData: boolean
      }
    }>(apiUrl(`/api/admin/intelligence/performance${suffix}`))
  },
  goldenSignals: (params?: { period?: "1h" | "24h" | "7d" }) => {
    const query = new URLSearchParams()
    if (params?.period) query.set("period", params.period)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<Record<string, unknown>>(apiUrl(`/api/admin/intelligence/golden-signals${suffix}`))
  },
  visibilityExplainability: () =>
    fetcher<Record<string, unknown>>(apiUrl("/api/intelligence/visibility/explainability")),
  visibilityTrustHealth: () =>
    fetcher<import("@/lib/intelligence/visibility-types").VisibilityTrustHealth>(
      apiUrl("/api/intelligence/visibility/trust-health"),
    ),
  visibilityMaturity: () =>
    fetcher<{ status?: string; org_id?: string; maturity?: import("@/lib/intelligence/visibility-types").IntelligenceMaturityView }>(
      apiUrl("/api/intelligence/visibility/maturity"),
    ),
  visibilityLearningHealth: () =>
    fetcher<Record<string, unknown>>(apiUrl("/api/intelligence/visibility/learning-health")),
  visibilityDomainHealth: () =>
    fetcher<import("@/lib/intelligence/visibility-types").VisibilityDomainHealth>(
      apiUrl("/api/intelligence/visibility/domain-health"),
    ),
  visibilityKnowledgeHealth: () =>
    fetcher<Record<string, unknown>>(apiUrl("/api/intelligence/visibility/knowledge-health")),
  visibilityExecutive: () =>
    fetcher<import("@/lib/intelligence/visibility-types").ExecutiveIntelligenceSummary>(
      apiUrl("/api/intelligence/visibility/executive"),
    ),
  visibilityAgent: (agentId: string) =>
    fetcher<import("@/lib/intelligence/visibility-types").AgentVisibilityProfile>(
      apiUrl(`/api/intelligence/visibility/agents/${encodeURIComponent(agentId)}`),
    ),
  cognitiveTurns: (params?: { limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<{
      traces: Array<{
        turn_id?: string
        surface?: string
        stages?: Array<{ stage?: string; ok?: boolean; ms?: number; meta?: Record<string, unknown> }>
        created_at?: string
        memory_summary?: Record<string, unknown>
        knowledge_summary?: Record<string, unknown>
        conversation_id?: string | null
        user_id?: string | null
        [key: string]: unknown
      }>
      orgId: string
      limit: number
      offset: number
    }>(apiUrl(`/api/admin/cognitive-turns${suffix}`))
  },
  cognitiveTurn: (turnId: string) =>
    fetcher<{
      trace: {
        turn_id?: string
        surface?: string
        stages?: Array<{ stage?: string; ok?: boolean; ms?: number; meta?: Record<string, unknown> }>
        created_at?: string
        memory_summary?: Record<string, unknown>
        knowledge_summary?: Record<string, unknown>
        [key: string]: unknown
      }
      orgId: string
    }>(apiUrl(`/api/admin/cognitive-turns/${encodeURIComponent(turnId)}`)),
}

export const architectureAdminApi = {
  aiOsStatus: () => fetcher<Record<string, unknown>>(apiUrl("/api/admin/ai-os/status")),
  predictiveOps: () => fetcher<Record<string, unknown>>(apiUrl("/api/admin/intelligence/predictive-ops")),
  learningStatus: () => fetcher<Record<string, unknown>>(apiUrl("/api/admin/learning/status")),
  optimizationSummary: () => fetcher<Record<string, unknown>>(apiUrl("/api/admin/optimization/summary")),
}

export type ChatAdminPersona = {
  persona_key: string
  label: string
  tone?: string | null
  verbosity?: string | null
  formality?: string | null
  is_org_default?: boolean
}

export const chatAdminApi = {
  personas: () =>
    fetcher<{ personas: ChatAdminPersona[]; org_default_persona: string }>(
      apiUrl("/api/admin/chat/personas"),
    ),
  setDefaultPersona: (persona_key: string) =>
    postJson<{ status: string; default_persona?: string; message?: string }>(
      apiUrl("/api/admin/chat/personas/default"),
      { persona_key },
    ),
}

export type MlAdminOrgModelStatus = {
  model_name: string
  catalog_status: string
  /** Runtime artifact loading evidence; never proves inference health or improvement. */
  runtime_status?: string
  live_inference_path?: string
  artifact_loaded?: boolean
  deployed_version?: string | number | null
  advisory_only?: boolean
  use_cases?: string[]
  activation?: string
  fallback?: string
  data_counts?: Record<string, number>
}

export type MlAdminCatalogResponse = {
  catalog: Record<string, Record<string, unknown>>
  orgTrainingStatus: Record<string, MlAdminOrgModelStatus>
  outcomeScores?: Record<string, number | null>
  inventory?: Record<string, ModelCapabilityInventory>
  learningCapabilities?: ModelCapabilityInventory[]
  learningActivity?: { enabled: boolean | null; activity_status: string; note: string }
}

export type ModelCapabilityInventory = {
  id: string; label: string; capabilities: string[]
  visibility: "operational" | "admin_technical"
  manual_training_supported: boolean
  training_unavailable_reason: string | null
  data_requirement: string | null
  artifact_readiness: string; inference_health: string; runtime_status: string
  fallback: string | null
  data_eligibility: { status: string; observed_counts: Record<string, number>; note: string }
  verified_outcomes_count: number | null
  outcome_evidence_status: string
}

export type MlAdminTrainResult = {
  model_name?: string
  org_id?: string
  trained?: boolean
  temporal?: boolean
  workflow_id?: string
  reason?: string
  required?: number
  query_rows?: number
  distinct_queries?: number
  resolved_candidates?: number
  training_examples?: number
  model_id?: string | null
  latency_ms?: number
  message?: string
}

export type TrainingPermission = {
  model_name: string; what: string; why: string; data: string; when: string; where: string;
  security: string; controls: string; scope_digest: string;
  consent_state: "pending" | "approved" | "paused" | "revoked" | "deferred";
  candidate_data_detected: boolean; observed_count: number | null; required_count: number | null;
  eligibility_note: string;
  permission_visible?: boolean;
  processing_kind?: "training" | "inference" | "generation" | "federation";
  sharing_scope?: string;
}

export const mlAdminApi = {
  trainingPermissions: () => fetcher<{ models: TrainingPermission[] }>(apiUrl("/api/admin/ml/training-permissions")),
  updateTrainingPermission: (modelName: string, state: "approved" | "paused" | "revoked" | "deferred", scopeDigest: string) =>
    postJson(apiUrl(`/api/admin/ml/training-permissions/${encodeURIComponent(modelName)}`), { state, scope_digest: scopeDigest }),
  listCatalog: () => fetcher<MlAdminCatalogResponse>(apiUrl("/api/admin/ml/models")),
  modelStatus: (modelName: string) =>
    fetcher<MlAdminOrgModelStatus>(apiUrl(`/api/admin/ml/models/${modelName}/status`)),
  trainModel: (modelName: string) =>
    postJson<MlAdminTrainResult>(apiUrl(`/api/admin/ml/models/${modelName}/train`), {}),
}

export type IntelligenceOutcomesAgentSummary = {
  agentId: string
  agentName?: string
  sampleSize: number
  minSampleSize: number
  sufficientData: boolean
  confidenceNote: string
  message?: string
  winRate?: number | null
  avgMetricDelta?: number | null
}

export type IntelligenceOutcomesResponse = {
  scopeNote: string
  confidenceNote: string
  minSampleSize: number
  pendingMeasurements: number
  observableMetrics: Array<{ connector: string; entityType: string; metric: string }>
  agentSummaries: IntelligenceOutcomesAgentSummary[]
}

// ============ Intelligence Core (Phase 2, 2026-09-11) ============
/** Real, backend-derived visual state — must map 1:1 to a Motion System state, never invented client-side. */
export type IntelligenceCoreVisualState =
  | "idle"
  | "flow-inward"
  | "trace"
  | "pending-approval"
  | "resolved"
  | "low-confidence"

export type IntelligenceCoreDepartment = {
  id: string
  eventsInWindow: number
  recentInflow: number
  recentResolved: number
  confidence: number | null
  state: IntelligenceCoreVisualState
}

export type IntelligenceCoreStateResponse = {
  generatedAt: string
  windowHours: number
  core: {
    state: IntelligenceCoreVisualState
    activeAgentRuns: number
    pendingWorkflowApprovals: number
    pendingMemoryApprovals: number
    pendingApprovalsTotal: number
  }
  departments: IntelligenceCoreDepartment[]
  note: string
}

/** G1 canonical intelligence metrics (typed semantics under UI lens labels). */
export type IntelligenceCanonicalMetrics = {
  knowledge: Record<string, number | null | undefined>
  learning: Record<string, number | null | undefined>
  predictions: Record<string, number | null | undefined>
  execution: Record<string, number | null | undefined>
  outcomes: Record<string, number | null | undefined>
}

export type IntelligencePageContextResponse = {
  snapshot: {
    generatedAt: string
    tenantId: string
    timeWindowHours: number
    coreState: string
    agents: Array<{
      id: string
      name: string
      role?: string | null
      department?: string | null
      businessLabel: string
      configuredStatus: string
      executionStatus: string
      isConfiguredActive: boolean
      isCurrentlyRunning: boolean
    }>
    predictions: Array<Record<string, unknown>>
    learnings: Array<Record<string, unknown>>
    models?: Array<Record<string, unknown>>
    knowledgeEntityTypes?: string[]
    metrics: IntelligenceCanonicalMetrics
    qualityFlags: string[]
    departments: Array<Record<string, unknown>>
    outcomes?: Array<Record<string, unknown>>
    signals?: Array<Record<string, unknown>>
    /** What couldn't be read, in plain words. Its counts are null, not 0. */
    unavailable?: string[]
  }
  graph: { nodes: Array<Record<string, unknown>>; edges: Array<Record<string, unknown>> }
  activeLens: string
  availableLenses: string[]
  metrics: IntelligenceCanonicalMetrics
  qualityFlags: string[]
  suggestedQuestions: string[]
  outcomePaths?: OutcomeAttributionPath[]
}

export type OutcomePathStepKind =
  | "objective"
  | "signal"
  | "prediction"
  | "agent_workflow"
  | "action"
  | "outcome"
  | "business_impact"
  | "learning"

export type OutcomePathStep = {
  kind: OutcomePathStepKind
  title: string
  label: string
  present: boolean
  evidence: string[]
  sourceRecordId?: string | null
  qualityNote?: string | null
}

export type OutcomeAttributionPath = {
  id: string
  scopeId: string
  scopeLabel: string
  steps: OutcomePathStep[]
  presentStepCount: number
  complete: boolean
}

// ============ Memory Promotion (v4) ============
export type PromotionThresholdComparison = {
  frequency: number | null
  departmentCount: number | null
  autoPromoteMinOccurrences: number
  autoPromoteMinDepartments: number
  meetsAutoThreshold: boolean
  canAutoPromote: boolean
}

export type PromotionCandidate = {
  id: string
  candidate_type?: string | null
  content?: string | null
  memory_category?: string | null
  status?: string | null
  source_table?: string | null
  frequency?: number | null
  department_count?: number | null
  metadata?: Record<string, unknown> | null
  updated_at?: string | null
  thresholdComparison?: PromotionThresholdComparison
  [key: string]: unknown
}

export type PromotionCandidatesResponse = {
  items: PromotionCandidate[]
  total: number
  limit: number
  offset: number
}

export type AutoPromotionRecord = {
  memory_id?: string | null
  candidate_id?: string | null
  source_table?: string | null
  action?: string | null
  decided_at?: string | null
  decided_by?: string | null
  promotionPath?: string | null
  decisionReasoning?: string | null
  rollbackPath?: string | null
  [key: string]: unknown
}

export type RecentAutoPromotionsResponse = {
  items: AutoPromotionRecord[]
  since: string
  rollbackEndpoint: string
}

export const memoryPromotionApi = {
  candidates: (params?: { status?: string; source?: string; limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.status) query.set("status", params.status)
    if (params?.source) query.set("source", params.source)
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<PromotionCandidatesResponse>(apiUrl(`/api/admin/memory-promotion/candidates${suffix}`))
  },
  approve: (candidateId: string) =>
    postJson<Record<string, unknown>>(
      apiUrl(`/api/admin/memory-promotion/candidates/${candidateId}/approve`),
      {},
    ),
  /** Reword a memory that is still waiting for review. */
  edit: (candidateId: string, content: string) =>
    patchJson<Record<string, unknown>>(apiUrl(`/api/admin/memory-promotion/candidates/${candidateId}`), { content }),
  /** Suggest a fix for a memory already in use; an admin reviews it before it replaces the old one. */
  correct: (candidateId: string, content: string, reason?: string) =>
    postJson<PromotionCandidate>(apiUrl(`/api/admin/memory-promotion/candidates/${candidateId}/correction`), {
      content,
      reason: reason?.trim() || null,
    }),
  reject: (candidateId: string, reason?: string) =>
    postJson<{ status: string }>(
      apiUrl(`/api/admin/memory-promotion/candidates/${candidateId}/reject`),
      { reason: reason ?? null },
    ),
  recentAutoPromotions: (params?: { since?: string; limit?: number }) => {
    const query = new URLSearchParams()
    if (params?.since) query.set("since", params.since)
    if (params?.limit != null) query.set("limit", String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<RecentAutoPromotionsResponse>(
      apiUrl(`/api/admin/memory-promotion/recent-auto-promotions${suffix}`),
    )
  },
  audit: (params?: { memoryId?: string; since?: string; limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.memoryId) query.set("memory_id", params.memoryId)
    if (params?.since) query.set("since", params.since)
    if (params?.limit != null) query.set("limit", String(params.limit))
    if (params?.offset != null) query.set("offset", String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<Record<string, unknown>>(apiUrl(`/api/admin/memory-promotion/audit${suffix}`))
  },
  rollback: (memoryId: string, reason: string) =>
    postJson<{ status: string }>(
      apiUrl(`/api/admin/memory-promotion/memories/${memoryId}/rollback`),
      { reason },
    ),
}

// ============ Settings ============
export interface WorkspaceDefaults {
  accentColor: string
  timeZone: string
}

export interface ApprovalRules {
  customerEmailApproval: boolean
  twoApprovalsHighRisk: boolean
  autoApproveReadOnly: boolean
  escalatePastDue: boolean
  sla: "1h" | "4h" | "1bd"
  slaMinutes: number
}

export const settingsApi = {
  get: () => fetcher<Record<string, unknown>>(apiUrl("/api/settings")),
  update: (data: Record<string, unknown>) => patchJson<Record<string, unknown>>(apiUrl("/api/settings"), data),
  
  // Organization
  getOrg: () => fetcher<{ organization: Record<string, unknown> }>(apiUrl("/api/settings/organization")),
  updateOrg: (data: Record<string, unknown>) =>
    patchJson<{ organization: Record<string, unknown> }>(apiUrl("/api/settings/organization"), data),
  uploadOrgLogo: async (file: File) => {
    const form = new FormData()
    form.append("logo", file)
    const response = await apiFetch(apiUrl("/api/settings/organization/logo"), {
      method: "POST",
      body: form,
    })
    if (!response.ok) {
      const error = await response.json().catch(() => ({}))
      throw new Error(
        extractApiErrorMessage(error) || `Logo upload failed: ${response.status}`,
      )
    }
    return response.json() as Promise<{
      organization?: Record<string, unknown>
      logoUrl?: string | null
    }>
  },
  removeOrgLogo: () =>
    deleteJson<{ organization?: Record<string, unknown>; logoUrl: null }>(
      apiUrl("/api/settings/organization/logo"),
    ),
  // Workspace defaults (accent colour, time zone) and Human in the loop rules
  getWorkspace: () => fetcher<{ workspace: WorkspaceDefaults }>(apiUrl("/api/settings/workspace")),
  updateWorkspace: (data: Partial<WorkspaceDefaults>) =>
    patchJson<{ workspace: WorkspaceDefaults }>(apiUrl("/api/settings/workspace"), data),
  getApprovalRules: () => fetcher<{ rules: ApprovalRules }>(apiUrl("/api/settings/approval-rules")),
  updateApprovalRules: (data: Partial<Omit<ApprovalRules, "slaMinutes">>) =>
    patchJson<{ rules: ApprovalRules }>(apiUrl("/api/settings/approval-rules"), data),
  
  // Team
  listTeamMembers: () => fetcher<{ team: User[] }>(apiUrl("/api/settings/team")),
  inviteMember: (email: string, role?: string, sendInvite = true) =>
    postJson<{ member: User }>(apiUrl("/api/settings/team"), { email, role, send_invite: sendInvite }),
  updateMember: (data: { id?: string; email?: string; role?: string; full_name?: string }) =>
    patchJson<{ member: User }>(apiUrl("/api/settings/team"), data),
  removeMember: async (userId: string) => {
    const response = await apiFetch(apiUrl("/api/settings/team"), {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: userId }),
    })
    if (!response.ok) {
      const error = await response.json().catch(() => ({}))
      throw new Error(error.detail || `Request failed: ${response.status}`)
    }
  },

  // API Keys
  listApiKeys: () => fetcher<ApiKeyListResponse>(apiUrl("/api/settings/api-keys")),
  createApiKey: (name: string) => postJson<{ apiKey: ApiKey }>(apiUrl("/api/settings/api-keys"), { name }),
  rotateApiKey: (id: string) =>
    postJson<{ apiKey: ApiKey }>(apiUrl(`/api/settings/api-keys/${id}/rotate`), {}),
  revokeApiKey: (id: string) =>
    patchJson<{ apiKey: ApiKey }>(apiUrl("/api/settings/api-keys"), { id, status: "revoked" }),

  // Outbound webhooks (org-scoped Supabase-backed settings)
  listWebhooks: () =>
    fetcher<{ webhooks: Array<{ id: string; url: string; events: string[]; status: string }> }>(
      apiUrl("/api/settings/webhooks"),
    ),
  createWebhook: (data: { url: string; events: string[]; status?: string }) =>
    postJson<{ webhook: { id: string; url: string; events: string[]; status: string } }>(
      apiUrl("/api/settings/webhooks"),
      data,
    ),
  deleteWebhook: async (id: string) => {
    const response = await apiFetch(apiUrl("/api/settings/webhooks"), {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    })
    if (!response.ok) {
      const error = await response.json().catch(() => ({}))
      throw new Error(error.error || error.detail || `Request failed: ${response.status}`)
    }
  },

  // Lite seats / departments
  getLiteSeats: () => fetcher<LiteSeatsResponse>(apiUrl("/api/settings/lite-seats")),
  createDepartment: (data: { name: string; lite_seat_allocation: number; department_admin_id?: string }) =>
    postJson<{ department: Record<string, unknown> }>(apiUrl("/api/settings/lite-seats"), data),
  updateDepartment: (data: {
    id: string
    name?: string
    lite_seat_allocation?: number
    department_admin_id?: string
  }) => patchJson<{ department: Record<string, unknown> }>(apiUrl("/api/settings/lite-seats"), data),
  deleteDepartment: async (departmentId: string) => {
    const response = await apiFetch(apiUrl(`/api/settings/lite-seats?departmentId=${encodeURIComponent(departmentId)}`), {
      method: "DELETE",
    })
    if (!response.ok) {
      const error = await response.json().catch(() => ({}))
      throw new Error(error.detail || `Request failed: ${response.status}`)
    }
  },
  addDepartmentMember: (data: { department_id: string; user_email: string; role?: string; send_invite?: boolean }) =>
    postJson<{ member: Record<string, unknown> }>(apiUrl("/api/settings/lite-seats/members"), data),
  removeDepartmentMember: async (departmentId: string, userId: string) => {
    const response = await apiFetch(
      apiUrl(
        `/api/settings/lite-seats/members?departmentId=${encodeURIComponent(departmentId)}&userId=${encodeURIComponent(userId)}`,
      ),
      { method: "DELETE" },
    )
    if (!response.ok) {
      const error = await response.json().catch(() => ({}))
      throw new Error(error.detail || `Request failed: ${response.status}`)
    }
  },
  getLiteMembership: () =>
    fetcher<{ is_lite: boolean; is_admin: boolean; department: { id: string; name: string } | null }>(
      apiUrl("/api/settings/lite-membership"),
    ),

  // Meson addons
  getMesonAddons: () => fetcher<MesonAddonsResponse>(apiUrl("/api/settings/meson-addons")),
  toggleMesonAddon: (code: string, enabled: boolean) =>
    patchJson<{ subscription: Record<string, unknown> }>(apiUrl("/api/settings/meson-addons"), { code, enabled }),

  // Usage-based billing
  getBillingUsage: () => fetcher<BillingUsageResponse>(apiUrl("/api/settings/billing-usage")),

  // STA-316 Memory Option B — opaque-token entity embeddings (opt-in)
  getMemoryEntityEmbeddings: () =>
    fetcher<{ memoryEntityEmbeddings: { enabled: boolean; connectors: string[] } }>(
      apiUrl("/api/settings/memory-entity-embeddings"),
    ),
  updateMemoryEntityEmbeddings: (data: { enabled: boolean; connectors: string[] }) =>
    putJson<{ memoryEntityEmbeddings: { enabled: boolean; connectors: string[] } }>(
      apiUrl("/api/settings/memory-entity-embeddings"),
      data,
    ),

  // Human-in-the-loop policies (admin)
  listHitlPolicies: () =>
    fetcher<{ policies: Array<Record<string, unknown>> }>(apiUrl("/api/settings/hitl-policies")),
  createHitlPolicy: (data: {
    name: string
    enabled?: boolean
    scope_type: "org" | "department" | "user"
    department_id?: string | null
    subject_user_id?: string | null
    action_kinds: Array<"read" | "write" | "delete">
    approver_roles?: string[]
    approver_user_ids?: string[]
    required_approvals?: number
  }) => postJson<{ policy: Record<string, unknown> }>(apiUrl("/api/settings/hitl-policies"), data),
  updateHitlPolicy: (policyId: string, data: Record<string, unknown>) =>
    patchJson<{ policy: Record<string, unknown> }>(
      apiUrl(`/api/settings/hitl-policies/${policyId}`),
      data,
    ),
  deleteHitlPolicy: (policyId: string) =>
    deleteJson<{ ok: boolean }>(apiUrl(`/api/settings/hitl-policies/${policyId}`)),
}

// ============ Environments ============
export const environmentsApi = {
  list: () =>
    fetcher<{ environments: { id: string; name: string; is_default: boolean }[] }>(apiUrl("/api/environments")),
  create: (data: { name: string }) =>
    postJson<{ id: string; name: string }>(apiUrl("/api/environments"), data),
  delete: (id: string) => deleteRequest(apiUrl(`/api/environments/${id}`)),
}

// ============ Organizations ============
export const organizationsApi = {
  list: () => fetcher<{ organizations: Organization[] }>(apiUrl("/api/organizations")),
  get: (id: string) => fetcher<Organization>(apiUrl(`/api/organizations/${id}`)),
  create: (data: { name: string; slug?: string }) =>
    postJson<Organization>(apiUrl("/api/organizations"), data),
  update: (id: string, data: Partial<Organization>) =>
    patchJson<Organization>(apiUrl(`/api/organizations/${id}`), data),
  delete: (id: string) => deleteRequest(apiUrl(`/api/organizations/${id}`)),
  switch: (id: string) => postJson<{ token: string }>(apiUrl(`/api/organizations/${id}/switch`), {}),
  listMembers: (orgId: string) =>
    fetcher<{ members: (User & { role: string })[] }>(apiUrl(`/api/organizations/${orgId}/members`)),
  inviteMember: (orgId: string, email: string, role?: string, sendInvite = true) =>
    postJson<void>(apiUrl(`/api/organizations/${orgId}/members/invite`), { email, role, send_invite: sendInvite }),
  updateMemberRole: (orgId: string, userId: string, role: string) =>
    patchJson<void>(apiUrl(`/api/organizations/${orgId}/members/${userId}`), { role }),
  removeMember: (orgId: string, userId: string) =>
    deleteRequest(apiUrl(`/api/organizations/${orgId}/members/${userId}`)),
  transferOwnership: (orgId: string, newOwnerId: string) =>
    postJson<void>(apiUrl(`/api/organizations/${orgId}/transfer`), { new_owner_id: newOwnerId }),
}

export type OrgRolePermissionsMatrix = {
  roles: string[]
  capabilities: Array<{
    key: string
    capability: string
    access: Record<string, boolean>
  }>
}

export const orgApi = {
  getRolePermissions: () => fetcher<OrgRolePermissionsMatrix>(apiUrl("/api/org/role-permissions")),
}

// ============ Notifications ============
/** Per-event delivery: in app (bell), email and Slack direct message. */
export interface NotificationChannelPreference {
  bell_enabled: boolean
  email_enabled: boolean
  slack_enabled?: boolean
}

export const notificationsApi = {
  list: (filters?: { unread_only?: boolean; limit?: number; offset?: number }) => {
    const params = new URLSearchParams()
    if (filters?.unread_only) params.set("unread_only", "true")
    if (filters?.limit) params.set("limit", String(filters.limit))
    if (filters?.offset) params.set("offset", String(filters.offset))
    const query = params.toString()
    return fetcher<NotificationListResponse>(apiUrl(`/api/notifications${query ? `?${query}` : ""}`))
  },
  getUnreadCount: () =>
    fetcher<{ count: number }>(apiUrl("/api/notifications/unread-count")),
  markRead: (id: string) =>
    postJson<void>(apiUrl(`/api/notifications/${id}/read`), {}),
  markAllRead: () =>
    postJson<void>(apiUrl("/api/notifications/read-all"), {}),
  archive: (id: string) =>
    postJson<void>(apiUrl(`/api/notifications/${id}/archive`), {}),
  delete: (id: string) =>
    deleteRequest(apiUrl(`/api/notifications/${id}`)),
  getPreferences: () =>
    fetcher<{ preferences: Record<string, NotificationChannelPreference> }>(
      apiUrl("/api/notifications/preferences"),
    ),
  updatePreferences: (preferences: Record<string, Partial<NotificationChannelPreference>>) =>
    patchJson<{ ok: boolean; preferences?: Record<string, NotificationChannelPreference> }>(
      apiUrl("/api/notifications/preferences"),
      preferences,
    ),
  streamUrl: () => apiUrl("/api/notifications/stream"),
}

// ============ Onboarding ============
export const onboardingApi = {
  getProgress: () =>
    fetcher<OnboardingProgress>(apiUrl("/api/onboarding")),
  bootstrap: () =>
    postJson<{
      org_id: string
      seeded: boolean
      agents_created: number
      workflows_created: number
      runs_created: number
      welcome_message: string
    }>(apiUrl("/api/onboarding/bootstrap"), {}),
  completeStep: (stepKey: string, data?: Record<string, unknown>) =>
    postJson<OnboardingProgress>(apiUrl("/api/onboarding/complete-step"), {
      step_key: stepKey,
      data,
    }),
  skip: () =>
    postJson<void>(apiUrl("/api/onboarding/skip"), {}),
  welcomeComplete: (role: string, skippedOptional = false) =>
    postJson<OnboardingProgress>(apiUrl("/api/onboarding/welcome-complete"), {
      role,
      skipped_optional: skippedOptional,
    }),
  reset: () =>
    postJson<OnboardingProgress>(apiUrl("/api/onboarding/reset"), {}),
}

// ============ Seat-scoped work surfaces (shared shell; not a second product) ============
export const liteApi = {
  // Assign Work
  getAvailableWorkflows: () =>
    fetcher<{ workflows: { id: string; name: string; description?: string; required_inputs: string[] }[] }>(
      apiUrl("/api/lite/workflows")
    ),
  assignWork: (workflowId: string, inputs: Record<string, unknown>, notes?: string) =>
    postJson<{ task_id: string }>(apiUrl("/api/lite/assign"), {
      workflow_id: workflowId,
      inputs,
      notes,
    }),

  // Tasks
  listTasks: (filters?: { status?: string }) => {
    const params = new URLSearchParams()
    if (filters?.status) params.set("status", filters.status)
    const query = params.toString()
    return fetcher<{ tasks: LiteTask[] }>(apiUrl(`/api/lite/tasks${query ? `?${query}` : ""}`))
  },
  getTask: (id: string) => fetcher<LiteTask>(apiUrl(`/api/lite/tasks/${id}`)),
  cancelTask: (id: string) => postJson<void>(apiUrl(`/api/lite/tasks/${id}/cancel`), {}),

  // Deliverables
  listDeliverables: () =>
    fetcher<{ deliverables: LiteDeliverable[] }>(apiUrl("/api/lite/deliverables")),
  downloadDeliverable: (id: string) =>
    apiFetch(apiUrl(`/api/lite/deliverables/${id}/download`)),

  // Results
  getResults: (range?: string) => {
    const params = range ? `?range=${range}` : ""
    return fetcher<{ summary: LiteResultsSummary; recent: LiteTask[] }>(
      apiUrl(`/api/lite/results${params}`)
    )
  },
}

// ============ SSO ============
export const ssoApi = {
  getConfig: () =>
    fetcher<SSOConfiguration | null>(apiUrl("/api/auth/sso/config")),
  saveConfig: (data: SSOConfigurationCreate) =>
    postJson<SSOConfiguration>(apiUrl("/api/auth/sso/config"), data),
  enable: () =>
    postJson<{ enabled: boolean }>(apiUrl("/api/auth/sso/config/enable"), {}),
  disable: () =>
    postJson<{ enabled: boolean }>(apiUrl("/api/auth/sso/config/disable"), {}),
  deleteConfig: () =>
    deleteRequest(apiUrl("/api/auth/sso/config")),
  initLogin: () =>
    // This site's own address, so the cookie it sets comes back with the provider's answer.
    postJson<SSOInitResponse>("/api/auth/sso/init", {}),
  domains: () => fetcher<{ domains: SignInDomain[] }>(apiUrl("/api/auth/sso/domains")),
  addDomain: (domain: string) => postJson<SignInDomain>(apiUrl("/api/auth/sso/domains"), { domain }),
  checkDomain: (id: string) => postJson<SignInDomain>(apiUrl(`/api/auth/sso/domains/${id}/verify`), {}),
  removeDomain: (id: string) => deleteRequest(apiUrl(`/api/auth/sso/domains/${id}`)),
}

// Convenience export for all APIs
// ============ Enterprise Admin ============
/** A saved Reports view, shared with everyone in the organization. */
export type IntelligenceReportView = {
  id: string
  label: string
  templateId: "business" | "agent" | "prediction" | "governance"
  periodDays: 7 | 30 | 90
  savedAt: string
  savedByName: string | null
  mine: boolean
  canRemove: boolean
}

export type IntelligenceReportCadence = "monday" | "friday" | "month_start"
export type IntelligenceReportTime = "08:00" | "12:00" | "17:00"

/** One person's scheduled report email. */
export type IntelligenceReportSchedule = {
  templateId: IntelligenceReportView["templateId"]
  periodDays: 7 | 30 | 90
  cadence: IntelligenceReportCadence
  time: IntelligenceReportTime
  enabled: boolean
  timezone: string
  lastSentAt: string | null
  lastError: string | null
}

export type IntelligenceReportScheduleResponse = {
  schedule: IntelligenceReportSchedule | null
  emailEnabled: boolean
}

/** Intelligence › Reports: saved views (org-wide) and scheduled report email (per person). */
export const intelligenceReportsApi = {
  listViews: () => fetcher<{ views: IntelligenceReportView[] }>(apiUrl("/api/intelligence/reports/views")),
  saveView: (body: { templateId: IntelligenceReportView["templateId"]; periodDays: number; label?: string }) =>
    postJson<{ view: IntelligenceReportView }>(apiUrl("/api/intelligence/reports/views"), body),
  deleteView: (id: string) =>
    deleteJson<{ removed: boolean }>(apiUrl(`/api/intelligence/reports/views/${encodeURIComponent(id)}`)),
  getSchedule: () => fetcher<IntelligenceReportScheduleResponse>(apiUrl("/api/intelligence/reports/schedule")),
  putSchedule: (body: {
    templateId: IntelligenceReportView["templateId"]
    periodDays: number
    cadence: IntelligenceReportCadence
    time: IntelligenceReportTime
    enabled: boolean
  }) => putJson<IntelligenceReportScheduleResponse>(apiUrl("/api/intelligence/reports/schedule"), body),
}

export type RevenueOpportunityRow = {
  id: string
  label: string
  kind: string
  source: string
  amount: number
  currency: string
  closeDate: string
  pastCloseDate: boolean
  href: string | null
}

export type RevenueOpportunities = {
  status: "ready" | "not_connected" | "needs_reconnect" | "error"
  error: string | null
  lookaheadDays: number
  method: string
  /** Null when no amount is recorded in a connected CRM — never a made-up 0. */
  total: number | null
  currency: string
  count: number
  rows: RevenueOpportunityRow[]
  moreCount: number
  otherCurrencies: Record<string, number>
  unpricedCount: number
  toCollect: { total: number; currency: string; count: number; overdueCount: number } | null
  generatedAt: string
}

export type ShareFindingPerson = { id: string; name: string }
export type ShareFindingChannel = { id: string; name: string; private: boolean; members: number | null }
export type ShareFindingApp = {
  id: "slack" | "email"
  name: string
  channels: ShareFindingChannel[]
  people: ShareFindingPerson[]
}
export type ShareFindingOptions = { apps: ShareFindingApp[]; unavailable: string[] }
export type ShareFindingRequest = {
  app: ShareFindingApp["id"]
  channelId?: string | null
  personId?: string | null
  title: string
  summary?: string
  note?: string
  path?: string
  findingId?: string
}
export type ShareFindingResult = {
  shared: boolean
  app: ShareFindingApp["id"]
  destination: string
  url: string | null
  sharedAt: string
}

export const intelligenceFindingsApi = {
  revenueOpportunities: (refresh = false) =>
    fetcher<RevenueOpportunities>(
      apiUrl(`/api/intelligence/revenue-opportunities${refresh ? "?refresh=true" : ""}`),
    ),
  shareOptions: () => fetcher<ShareFindingOptions>(apiUrl("/api/intelligence/share/options")),
  share: (body: ShareFindingRequest) => postJson<ShareFindingResult>(apiUrl("/api/intelligence/share"), body),
  forecastSnoozes: () => fetcher<{ snoozes: ForecastSnooze[] }>(apiUrl("/api/intelligence/forecasts/snoozes")),
  snoozeForecast: (body: { key: string; title: string; days: 1 | 7 | 30 }) =>
    postJson<ForecastSnooze>(apiUrl("/api/intelligence/forecasts/snooze"), body),
  unsnoozeForecast: (key: string) =>
    postJson<{ removed: boolean }>(apiUrl("/api/intelligence/forecasts/unsnooze"), { key }),
}

/** A forecast hidden from Forecasts for the whole team until `until`. */
export type ForecastSnooze = { key: string; until: string; title: string; by: string }

export const enterpriseApi = {
  // Data residency
  getDataRegion: () => fetcher<EnterpriseDataRegion>(apiUrl("/api/enterprise/data-region")),
  updateDataRegion: (data: { region: EnterpriseDataRegion["region"] }) =>
    putJson<EnterpriseDataRegion>(apiUrl("/api/enterprise/data-region"), data),

  // Branding
  getBranding: () => fetcher<EnterpriseBranding>(apiUrl("/api/enterprise/branding")),
  updateBranding: (data: Partial<EnterpriseBranding>) =>
    putJson<EnterpriseBranding>(apiUrl("/api/enterprise/branding"), data),
  getDomainInstructions: () =>
    fetcher<EnterpriseDomainInstructions>(apiUrl("/api/enterprise/branding/domain-instructions")),
  verifyDomain: () =>
    postJson<EnterpriseDomainVerifyResult>(apiUrl("/api/enterprise/branding/verify-domain"), {}),

  // Workforce analytics
  getWorkforceAnalytics: () =>
    fetcher<EnterpriseWorkforceAnalytics>(apiUrl("/api/enterprise/workforce-analytics")),

  // Cost attribution
  getCostAttribution: () =>
    fetcher<EnterpriseCostAttribution>(apiUrl("/api/enterprise/cost-attribution")),

  // Per-agent ROI (measured cost + operational counts + labeled estimates)
  getAgentRoi: (params?: { periodDays?: number; agentId?: string }) => {
    const qs = new URLSearchParams()
    if (params?.periodDays) qs.set("period_days", String(params.periodDays))
    if (params?.agentId) qs.set("agent_id", params.agentId)
    const suffix = qs.toString() ? `?${qs.toString()}` : ""
    return fetcher<AgentRoiReport>(apiUrl(`/api/enterprise/agent-roi${suffix}`))
  },

  // Autonomous run budgets (STA-109)
  getAutonomousRunBudgets: () =>
    fetcher<EnterpriseAutonomousRunBudgets>(apiUrl("/api/enterprise/autonomous-run-budgets")),
  updateAutonomousRunBudgets: (data: Partial<AutonomousRunBudgetLimits> & { unset?: string[] }) =>
    putJson<EnterpriseAutonomousRunBudgets>(apiUrl("/api/enterprise/autonomous-run-budgets"), data),
  updateAgentRunBudgets: (
    agentId: string,
    data: Partial<AutonomousRunBudgetLimits> & { unset?: string[] },
  ) =>
    putJson<{
      agent: unknown
      limits: AutonomousRunBudgetLimits
      usageToday: AutonomousRunBudgetUsage
      usageDate: string
    }>(apiUrl(`/api/agents/${agentId}/run-budgets`), data),

  // HIPAA (STA-110)
  getHipaa: () => fetcher<EnterpriseHipaaStatus>(apiUrl("/api/enterprise/hipaa")),
  acceptHipaaBaa: (data?: { baaVersion?: string }) =>
    postJson<EnterpriseHipaaStatus>(apiUrl("/api/enterprise/hipaa/accept-baa"), data ?? {}),
  updateHipaa: (data: { enabled: boolean }) =>
    putJson<EnterpriseHipaaStatus>(apiUrl("/api/enterprise/hipaa"), data),

  // EU AI Act transparency (STA-112)
  getTransparencyLogs: (params?: { from?: string; to?: string; limit?: number }) => {
    const query = new URLSearchParams()
    if (params?.from) query.set("from", params.from)
    if (params?.to) query.set("to", params.to)
    if (params?.limit) query.set("limit", String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<EnterpriseTransparencyLogsResponse>(
      apiUrl(`/api/enterprise/transparency-logs${suffix}`),
    )
  },
  exportTransparencyLogs: (params?: { from?: string; to?: string }) => {
    const query = new URLSearchParams()
    if (params?.from) query.set("from", params.from)
    if (params?.to) query.set("to", params.to)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<EnterpriseTransparencyExport>(
      apiUrl(`/api/enterprise/transparency-logs/export${suffix}`),
    )
  },

  // SIEM
  getSiem: () => fetcher<EnterpriseSiemConfig>(apiUrl("/api/enterprise/siem")),
  updateSiem: (data: { enabled?: boolean; endpoint?: string | null; secret?: string | null; events?: EnterpriseSiemEventType[] }) =>
    putJson<EnterpriseSiemConfig>(apiUrl("/api/enterprise/siem"), data),
  testSiem: () => postJson<EnterpriseSiemTestResult>(apiUrl("/api/enterprise/siem/test"), {}),

  // CS dashboard — integration health (STA-124)
  getIntegrationHealth: (lookbackDays = 30) =>
    fetcher<IntegrationHealthScore>(
      apiUrl(`/api/enterprise/integration-health?lookbackDays=${lookbackDays}`),
    ),
  recordIntegrationHealthSnapshot: (lookbackDays = 30) =>
    postJson<{ snapshot: IntegrationHealthSnapshot; health: IntegrationHealthScore }>(
      apiUrl(`/api/enterprise/integration-health/snapshot?lookbackDays=${lookbackDays}`),
      {},
    ),
  getIntegrationHealthHistory: (limit = 30) =>
    fetcher<IntegrationHealthHistoryResponse>(
      apiUrl(`/api/enterprise/integration-health/history?limit=${limit}`),
    ),

  // CS dashboard — integration suggestions (STA-123)
  getIntegrationSuggestions: (params?: { status?: string; connectorType?: string }) => {
    const query = new URLSearchParams()
    if (params?.status) query.set("status", params.status)
    if (params?.connectorType) query.set("connectorType", params.connectorType)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<IntegrationSuggestionsResponse>(apiUrl(`/api/enterprise/integration-suggestions${suffix}`))
  },
  scanIntegrationSuggestions: (lookbackDays = 30) =>
    postJson<IntegrationSuggestionScanResponse>(
      apiUrl(`/api/enterprise/integration-suggestions/scan?lookbackDays=${lookbackDays}`),
      {},
    ),
  dismissIntegrationSuggestion: (suggestionId: string) =>
    postJson<{ suggestion: IntegrationSuggestion }>(
      apiUrl(`/api/enterprise/integration-suggestions/${suggestionId}/dismiss`),
      {},
    ),
  applyIntegrationSuggestion: (suggestionId: string) =>
    postJson<IntegrationSuggestionApplyResponse>(
      apiUrl(`/api/enterprise/integration-suggestions/${suggestionId}/apply`),
      {},
    ),
  confirmIntegrationSuggestion: (suggestionId: string) =>
    postJson<IntegrationSuggestionApplyResponse>(
      apiUrl(`/api/enterprise/integration-suggestions/${suggestionId}/confirm`),
      {},
    ),
}

// ============ Storage (usage meter, bring-your-own file storage) ============
export type StorageCategory = "knowledge" | "memories" | "conversations" | "audit" | "files"

export interface StorageUsage {
  meterEnabled: boolean
  enforcementEnabled: boolean
  limitBytes: number | null
  warnRatio: number
  state: "unknown" | "unlimited" | "ok" | "warn" | "over"
  percentUsed: number | null
  categories: StorageCategory[]
  snapshot: {
    capturedAt: string
    snapshotDate: string
    totalBytes: number
    categories: Partial<Record<StorageCategory, { bytes: number; rows: number }>>
    method?: string | null
  } | null
}

export interface ByoStorageTarget {
  provider: "s3"
  endpointUrl: string | null
  region: string
  bucket: string
  pathPrefix: string
  accessKeyHint: string | null
  status: "untested" | "verified" | "failed"
  lastTestedAt: string | null
  lastTestError: string | null
  updatedAt: string | null
}

export interface ByoStorageStatus {
  flagEnabled: boolean
  entitled: boolean
  available: boolean
  target: ByoStorageTarget | null
  scope: string
}

export interface ByoStorageInput {
  endpointUrl?: string
  region: string
  bucket: string
  pathPrefix?: string
  accessKeyId?: string
  secretAccessKey?: string
}

export interface ByoStorageTestResult {
  ok: boolean
  steps: { put: boolean; head: boolean; delete: boolean }
  error: string | null
  testedAt: string
  target: ByoStorageTarget | null
}

export const storageApi = {
  getUsage: () => fetcher<StorageUsage>(apiUrl("/api/settings/storage/usage")),
  getByo: () => fetcher<ByoStorageStatus>(apiUrl("/api/settings/storage/byo")),
  saveByo: (data: ByoStorageInput) =>
    putJson<{ target: ByoStorageTarget; scope: string }>(apiUrl("/api/settings/storage/byo"), data),
  testByo: () => postJson<ByoStorageTestResult>(apiUrl("/api/settings/storage/byo/test"), {}),
  removeByo: () => deleteRequest(apiUrl("/api/settings/storage/byo")),
}

// ============ Knowledge sync (STA-45, org-admin) ============
export const knowledgeSyncApi = {
  listSyncJobs: (params?: { connectorId?: string; limit?: number }) => {
    const query = new URLSearchParams()
    if (params?.connectorId) query.set("connectorId", params.connectorId)
    if (params?.limit) query.set("limit", String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<KnowledgeSyncJobsResponse>(apiUrl(`/api/knowledge/sync-jobs${suffix}`))
  },
  triggerConnectorSync: (connectorId: string, data?: { fullSync?: boolean }) =>
    postJson<KnowledgeSyncTriggerResponse>(
      apiUrl(`/api/knowledge/connectors/${connectorId}/sync`),
      { fullSync: data?.fullSync ?? false },
    ),
  chooseRefresh: async (connectorId: string, every: string) => {
    const response = await apiFetch(apiUrl(`/api/admin/knowledge/connectors/${connectorId}/refresh`), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ every }),
    })
    const payload = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(extractApiErrorMessage(payload) || "The automatic refresh wasn't changed")
    return payload as { refresh: string }
  },
}

// ============ RAG admin ingest (STA-279) ============
export const ragAdminApi = {
  createSource: (data: {
    title: string
    type: string
    metadata?: Record<string, unknown>
    agent_id?: string
  }) =>
    postJson<{ id: string; title: string; type: string; metadata?: Record<string, unknown> }>(
      apiUrl("/api/rag/sources"),
      data,
    ),
  ingestText: (data: {
    sourceId: string
    title?: string
    text: string
    metadata?: Record<string, unknown>
  }) =>
    postJson<{
      ingest_id: string
      source_id: string
      status: string
    }>(apiUrl("/api/rag/ingest"), {
      source_id: data.sourceId,
      title: data.title,
      text: data.text,
      metadata: data.metadata,
    }),
  ingestFile: async (params: {
    sourceId: string
    file: File
    externalId?: string
    title?: string
    metadata?: Record<string, unknown>
  }) => {
    const form = new FormData()
    form.append("source_id", params.sourceId)
    form.append("file", params.file)
    if (params.externalId) form.append("external_id", params.externalId)
    if (params.title) form.append("title", params.title)
    if (params.metadata) form.append("metadata_json", JSON.stringify(params.metadata))
    const response = await apiFetch(apiUrl("/api/rag/ingest/file"), {
      method: "POST",
      body: form,
    })
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}))
      throw new Error(
        typeof payload === "object" && payload && "detail" in payload
          ? String((payload as { detail?: string }).detail)
          : "File ingest failed",
      )
    }
    return response.json() as Promise<{
      ingest_id: string
      status: string
      filename: string
      extracted_chars: number
    }>
  },
  embeddingStatus: () =>
    fetcher<{
      primary_provider: string
      openai_configured: boolean
      voyage_enabled: boolean
      voyage_configured: boolean
      corpus_dimension: number
      voyage_dimension: number
      voyage_dimension_compatible: boolean
      reindex_required_for_voyage: boolean
    }>(apiUrl("/api/rag/embedding-status")),
}

export const platformApi = {
  getCsWorkspaceTenants: (params?: { limit?: number; grade?: string; hideSnoozed?: boolean }) => {
    const query = new URLSearchParams()
    if (params?.limit) query.set("limit", String(params.limit))
    if (params?.grade) query.set("grade", params.grade)
    if (params?.hideSnoozed) query.set("hideSnoozed", "true")
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<PlatformCsWorkspaceResponse>(apiUrl(`/api/platform/cs-workspace/tenants${suffix}`))
  },
  backfillHealthSnapshots: (params?: { limit?: number; lookbackDays?: number }) => {
    const query = new URLSearchParams()
    if (params?.limit) query.set("limit", String(params.limit))
    if (params?.lookbackDays) query.set("lookbackDays", String(params.lookbackDays))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return postJson<PlatformCsSnapshotBackfillResponse>(
      apiUrl(`/api/platform/cs-workspace/snapshots/backfill${suffix}`),
      {},
    )
  },
  assignTenant: (orgId: string, data?: { note?: string }) =>
    postJson<PlatformCsTenantQueueActionResponse>(
      apiUrl(`/api/platform/cs-workspace/tenants/${encodeURIComponent(orgId)}/assign`),
      data ?? {},
    ),
  snoozeTenant: (orgId: string, hours: number) =>
    postJson<PlatformCsTenantQueueActionResponse>(
      apiUrl(`/api/platform/cs-workspace/tenants/${encodeURIComponent(orgId)}/snooze`),
      { hours },
    ),
  getCsAlerts: (params?: { limit?: number; offset?: number; alertType?: "failure" | "suggestion" }) => {
    const query = new URLSearchParams()
    if (params?.limit) query.set("limit", String(params.limit))
    if (params?.offset) query.set("offset", String(params.offset))
    if (params?.alertType) query.set("alertType", params.alertType)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<PlatformCsAlertsResponse>(apiUrl(`/api/platform/cs-workspace/alerts${suffix}`))
  },
  escalateTenant: (orgId: string, data?: { note?: string }) =>
    postJson<PlatformCsEscalateResponse>(
      apiUrl(`/api/platform/cs-workspace/tenants/${encodeURIComponent(orgId)}/escalate`),
      data ?? {},
    ),
}

export const federationApi = {
  // Partnerships — always use same-origin /api routes (Next rewrite → FastAPI)
  listPartnerships: () =>
    fetcher<{ partnerships: FederationPartnership[] }>("/api/federation/partnerships"),
  invitePartner: (partnerOrgId: string) =>
    postJson<{ partnership: FederationPartnership }>("/api/federation/partnerships", {
      partnerOrgId,
    }),
  acceptPartnership: (partnershipId: string) =>
    postJson<{ partnership: FederationPartnership }>(
      `/api/federation/partnerships/${partnershipId}/accept`,
      {},
    ),
  rejectPartnership: (partnershipId: string) =>
    postJson<{ partnership: FederationPartnership }>(
      `/api/federation/partnerships/${partnershipId}/reject`,
      {},
    ),
  revokePartnership: (partnershipId: string) =>
    postJson<{ partnership: FederationPartnership }>(
      `/api/federation/partnerships/${partnershipId}/revoke`,
      {},
    ),

  // Handoffs
  listHandoffs: (params?: { direction?: "all" | "inbound" | "outbound"; status?: string }) => {
    const query = new URLSearchParams()
    if (params?.direction) query.set("direction", params.direction)
    if (params?.status) query.set("status", params.status)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<{ handoffs: FederationHandoff[] }>(`/api/federation/handoffs${suffix}`)
  },
  createHandoff: (data: CreateFederationHandoffRequest) =>
    postJson<{ handoff: FederationHandoff }>("/api/federation/handoffs", data),
  acceptHandoff: (handoffId: string) =>
    postJson<{ handoff: FederationHandoff }>(
      `/api/federation/handoffs/${handoffId}/accept`,
      {},
    ),
  rejectHandoff: (handoffId: string, reason?: string) =>
    postJson<{ handoff: FederationHandoff }>(
      `/api/federation/handoffs/${handoffId}/reject`,
      { reason },
    ),

  // Connector grants
  listConnectorGrants: () =>
    fetcher<{ grants: FederationConnectorGrant[] }>("/api/federation/connector-grants"),
  proposeConnectorGrant: (data: CreateFederationConnectorGrantRequest) =>
    postJson<{ grant: FederationConnectorGrant }>("/api/federation/connector-grants", data),
  acceptConnectorGrant: (grantId: string) =>
    postJson<{ grant: FederationConnectorGrant }>(
      `/api/federation/connector-grants/${grantId}/accept`,
      {},
    ),
  rejectConnectorGrant: (grantId: string) =>
    postJson<{ grant: FederationConnectorGrant }>(
      `/api/federation/connector-grants/${grantId}/reject`,
      {},
    ),
  revokeConnectorGrant: (grantId: string) =>
    postJson<{ grant: FederationConnectorGrant }>(
      `/api/federation/connector-grants/${grantId}/revoke`,
      {},
    ),

  // Delegated tasks
  listDelegatedTasks: (params?: { direction?: "all" | "inbound" | "outbound"; status?: string }) => {
    const query = new URLSearchParams()
    if (params?.direction) query.set("direction", params.direction)
    if (params?.status) query.set("status", params.status)
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<{ tasks: FederationDelegatedTask[] }>(`/api/federation/delegated-tasks${suffix}`)
  },
  createDelegatedTask: (data: CreateFederationDelegatedTaskRequest) =>
    postJson<{ task: FederationDelegatedTask }>("/api/federation/delegated-tasks", data),
  acceptDelegatedTask: (taskId: string) =>
    postJson<{ task: FederationDelegatedTask }>(`/api/federation/delegated-tasks/${taskId}/accept`, {}),
  rejectDelegatedTask: (taskId: string, reason?: string) =>
    postJson<{ task: FederationDelegatedTask }>(
      `/api/federation/delegated-tasks/${taskId}/reject`,
      { reason: reason ?? "Declined by operator" },
    ),
}

// ============ Agent swarm (STA-119) ============
export const agentSwarmApi = {
  list: (params?: { status?: string; limit?: number }) => {
    const query = new URLSearchParams()
    if (params?.status) query.set("status", params.status)
    if (params?.limit) query.set("limit", String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ""
    return fetcher<AgentSwarmListResponse>(apiUrl(`/api/agent-swarm${suffix}`))
  },
  get: (swarmRunId: string) => fetcher<AgentSwarmRun>(apiUrl(`/api/agent-swarm/${swarmRunId}`)),
  start: (data: AgentSwarmStartRequest) =>
    postJson<AgentSwarmRun>(apiUrl("/api/agent-swarm/start"), data),
  aggregate: (swarmRunId: string) =>
    postJson<AgentSwarmRun>(apiUrl(`/api/agent-swarm/${swarmRunId}/aggregate`), {}),
  cancel: (swarmRunId: string) =>
    postJson<AgentSwarmRun>(apiUrl(`/api/agent-swarm/${swarmRunId}/cancel`), {}),
}

// ============ Vertical industry packs (STA-113–115) ============
export const verticalsApi = {
  getHealthcare: () => fetcher<Record<string, unknown>>(apiUrl("/api/verticals/healthcare")),
  installHealthcare: () => postJson<Record<string, unknown>>(apiUrl("/api/verticals/healthcare/install"), {}),
  getLegal: () => fetcher<Record<string, unknown>>(apiUrl("/api/verticals/legal")),
  installLegal: () => postJson<Record<string, unknown>>(apiUrl("/api/verticals/legal/install"), {}),
  getRealEstate: () => fetcher<Record<string, unknown>>(apiUrl("/api/verticals/real-estate")),
  installRealEstate: () => postJson<Record<string, unknown>>(apiUrl("/api/verticals/real-estate/install"), {}),
}

export const api = {
  auth: authApi,
  operators: operatorsApi,
  agents: agentsApi,
  workflows: workflowsApi,
  schedules: schedulesApi,
  runs: runsApi,
  agentInterrupts: agentInterruptsApi,
  approvals: approvalsApi,
  connectors: connectorsApi,
  marketplace: marketplaceApi,
  sources: sourcesApi,
  search: searchApi,
  training: trainingApi,
  mlModels: mlModelsApi,
  audit: auditApi,
  billing: billingApi,
  metrics: metricsApi,
  intelligence: intelligenceApi,
  chatAdmin: chatAdminApi,
  mlAdmin: mlAdminApi,
  memoryPromotion: memoryPromotionApi,
  settings: settingsApi,
  environments: environmentsApi,
  organizations: organizationsApi,
  notifications: notificationsApi,
  onboarding: onboardingApi,
  lite: liteApi,
  sso: ssoApi,
  enterprise: enterpriseApi,
  knowledgeSync: knowledgeSyncApi,
  ragAdmin: ragAdminApi,
  federation: federationApi,
  agentSwarm: agentSwarmApi,
  platform: platformApi,
  verticals: verticalsApi,
}

export default api

// ---------------------------------------------------------------------------
// Gravitre 3.0 Plus (Phases 5-9). Each backend route answers 404 while its
// flag is off; the surfaces that use these treat 404 as "not switched on".

export type AccountHealthStatus = "healthy" | "watch" | "at_risk" | "unknown"

export interface AccountHealthDimension {
  key: string
  label: string
  kind: "leading" | "lagging"
  definition: string
  status: AccountHealthStatus
  value: unknown
  note: string | null
  evidence: string[]
  coverage: Record<string, unknown>
}

export interface AccountHealth {
  entity: { id: string; name: string | null; systems: string[] }
  dimensions: AccountHealthDimension[]
  statusCounts: Partial<Record<AccountHealthStatus, number>>
  compositeScore: null
  generatedAt: string
}

export interface AccountHealthListItem {
  entity: { id: string; name: string | null; systems: string[] }
  statusCounts: Partial<Record<AccountHealthStatus, number>>
  atRisk: string[]
  watch: string[]
}

export interface RecommendationFeedItem {
  id: string
  kind: string
  title: string
  why: string
  evidence: string[]
  source: string
  score: number
  href: string | null
  actions: string[]
  advisoryOnly: boolean
  workObjectId?: string
  remedies?: Array<{ label: string; href: string; why: string }>
}

export interface RecommendationFeed {
  items: RecommendationFeedItem[]
  sources: Record<string, "ok" | "off" | "error">
  generatedAt: string
}

export interface GoalLinkedProgress {
  goalId: string
  basis: "linked_work"
  completionPercentage: number | null
  linkedWork: { total: number; byStatus: Record<string, number> }
  linkedJobs: { total: number; byStatus: Record<string, number> }
}

export interface SourceDataGovernance {
  customerContext: { enabled: boolean; connectors: string[] }
  retentionDays: Record<string, number>
}

/** The governed Play run an accepted proposal can start. Accepting starts nothing. */
export interface PlayRunRequest {
  method: "POST"
  path: string
  playKey: string
  body: { installationId?: string; workObjectId: string; businessEntityId?: string }
  approvalGated: boolean
  operatingMode?: string | null
  blockedReason?: string
}

export const accountIntelligenceApi = {
  healthList: (limit = 20) =>
    fetcher<{ accounts: AccountHealthListItem[]; generatedAt: string }>(
      apiUrl(`/api/entities/health?limit=${limit}`),
    ),
  health: (entityId: string) =>
    fetcher<AccountHealth>(apiUrl(`/api/entities/${encodeURIComponent(entityId)}/health`)),
  feed: () => fetcher<RecommendationFeed>(apiUrl("/api/recommendations/feed")),
  acceptProposal: (workObjectId: string, reason?: string) =>
    postJson<{ workObject: { id: string; status: string }; playRunRequest?: PlayRunRequest }>(
      apiUrl(`/api/work-objects/${encodeURIComponent(workObjectId)}/accept`),
      { reason: reason ?? null },
    ),
  startPlayRun: (request: PlayRunRequest) =>
    postJson<{ playRunId: string; status: string; workObjectId?: string }>(apiUrl(request.path), request.body),
  dismissProposal: (workObjectId: string, reason?: string) =>
    postJson<{ workObject: { id: string; status: string } }>(
      apiUrl(`/api/work-objects/${encodeURIComponent(workObjectId)}/dismiss`),
      { reason: reason ?? null },
    ),
  goalLinkedProgress: (goalId: string) =>
    fetcher<GoalLinkedProgress>(apiUrl(`/api/goals/${encodeURIComponent(goalId)}/linked-progress`)),
  sourceGovernance: () =>
    fetcher<{ sourceDataGovernance: SourceDataGovernance }>(apiUrl("/api/settings/source-governance")),
  saveSourceGovernance: (policy: SourceDataGovernance) =>
    putJson<{ sourceDataGovernance: SourceDataGovernance }>(apiUrl("/api/settings/source-governance"), policy),
}

/** True when a Phase 5-9 route answered "not switched on" (404). */
export function isFeatureOff(error: unknown): boolean {
  return typeof error === "object" && error !== null && (error as { status?: unknown }).status === 404
}
