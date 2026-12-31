"use client"

// Workflow Builder - Main canvas for creating and editing workflows
// Includes: Agent, Task, Connector, Tool, Source, Approval, Decision, and Council node types
import { nextStepPosition, scrollToShow } from "@/lib/workflows/step-placement"
import { runStatusLabel } from "@/components/workflows/workflow-fleet-model"
import { looksLikeCode, plainLabel } from "@/lib/display-names"
import {
  useState,
  useCallback,
  useEffect,
  useRef,
  useMemo,
  use,
  startTransition,
  type ReactNode,
} from "react"
import useSWR from "swr"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { AppShell } from "@/components/gravitre/app-shell"
import { WorkflowIntelligenceDrawer } from "@/components/workflows/intelligence-drawer"
import { IntegrationSuggestionEvidenceBanner } from "@/components/workflows/integration-suggestion-evidence-banner"
import { NodeRunDebugPanel } from "@/components/workflows/node-run-debug-panel"
import { MesonCopilotPanel } from "@/components/workflows/meson-copilot-panel"
import { useBuilderSeed } from "@/components/workflows/builder-seed-context"
import {
  catalogActionIndex,
  connectedVendorSet,
  getConnectorValidationIssues,
  isUsableConnectorStatus,
} from "@/lib/workflows/builder-connector-validation"
import {
  NodeHandle,
  NodeHandles,
  NodeCategoryBar,
  NodeMark,
  NodeSelectionEdge,
  agentStepRole,
  handleDotClass,
  nodeAnchor,
  nodeCenter,
  nodeFootprint,
  nodeSurfaceClass,
  type NodeAnchorSide,
  type NodeConnectState,
} from "@/components/workflows/builder-node-chrome"
import { useIsMobile } from "@/hooks/use-mobile"
import {
  BuilderCanvasRail,
  BuilderInspector,
  BuilderRunTrace,
  BuilderWorkflowOverview,
  NODE_CATEGORY_ACCENTS,
  nodeCategory,
  type CanvasLibraryTab,
  type GraphEndNode,
  type InspectorMode,
} from "@/components/workflows/builder-chrome"
import { ScheduleEditorDialog } from "@/components/schedules/schedule-editor-dialog"
import { StatusBadge } from "@/components/gravitre/status-badge"
import { EnvironmentBadge } from "@/components/gravitre/environment-badge"
import { ModelSelector, ModelInheritanceChain } from "@/components/gravitre/model-selector"
import { ConnectorIcon } from "@/components/gravitre/connector-icon"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import {
  loadBuilderGraph,
  saveBuilderGraph,
  executeWorkflow,
  previewWorkflow,
  isPersistableWorkflowId,
  type CanvasWorkflowNode,
  type WorkflowMeta,
  type NodeState,
  type DecisionConfig,
  type DecisionPath,
  type CouncilConfig,
  type CouncilAgent,
  type DebateContribution,
} from "@/lib/workflows/builder-persistence"
import { agentDisplayName } from "@/lib/agents-roster"
import { saveProblem } from "@/lib/workflows/save-problem"
import { applyEnrichmentWorkflowSetup } from "@/lib/workflows/enrichment-workflow-setup"
import { isBranchingNode, reconcileBranchTargets } from "@/lib/workflows/branch-wiring"
import { BranchRoutingPanel, BranchTargetsEditor } from "@/components/workflows/branch-routing-panel"
import { classifyCanvasNodeWriteAuthority } from "@/lib/workflows/write-authority"
import type { WorkflowDryRunResponse } from "@/types/api"
import {
  agentsApi,
  ApiRequestError,
  connectorsApi,
  marketplaceApi,
  mesonApi,
  runsApi,
  sourcesApi,
  workflowsApi,
  type MesonAlert,
  type MesonInsight,
  type MesonSuggestion,
} from "@/lib/api"
import type { Connector } from "@/types/api"
import {
  allActions,
  type ConnectorActionCatalogResponse,
  type ConnectorActionDefinition,
} from "@/lib/connector-actions"
import {
  compiledConnectorAction,
  connectorConfigWithBind,
  resolveConnectorBind,
} from "@/lib/workflows/builder-connector-bind"
import {
  collectInstalledAgentIds,
  resolveCouncilAgentDefaults,
} from "@/lib/resolve-default-agent"
import {
  BUILDER_TOOL_PRESETS,
  agentLibrarySubtitle,
  agentNodeConfig,
  filterBuilderAgents,
  listAgentDepartments,
  listAgentRoles,
  type BuilderOrgAgent,
} from "@/lib/workflows/builder-agent-library"
import {
  evaluateNodeReadiness,
  showPathConditions,
} from "@/lib/workflows/builder-node-readiness"
import { interruptRequestedDescription, interruptRequestedMessage } from "@/lib/agent-interrupts"
import {
  applyRunStepsToNodes,
  countActiveRunSteps,
  formatFailedStepMessage,
  isTerminalRunStatus,
  mapExecuteSteps,
  pollWorkflowRun,
  resolveFailedStepNodeId,
  type RunMonitorSnapshot,
} from "@/lib/workflows/run-monitor"
import {
  ArrowLeft,
  Plus,
  Play,
  Save,
  Settings,
  Bot,
  Zap,
  Database,
  Plug,
  FileText,
  Shield,
  ChevronRight,
  ChevronDown,
  X,
  GripVertical,
  Trash2,
  Copy,
  MoreHorizontal,
  Search,
  Workflow,
  ArrowRight,
  CheckCircle,
  AlertTriangle,
  Loader2,
  Lightbulb,
  Clock,
  PanelRightOpen,

  CircleDot,
  LayoutGrid,
  Activity,
  Link2,
  GitBranch,
  GitMerge,
  Split,
  Repeat,

  MessageSquare,
  ThumbsUp,
  ThumbsDown,
  RotateCcw,
  History,
  Target,
  Gauge,
  FileSearch,
  Users,
  ExternalLink,
  RefreshCw,
  Pause,
  XCircle,
  PenLine,
} from "lucide-react"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { cn } from "@/lib/utils"
import { departmentIconFor } from "@/lib/department-icons"
import { useAgentDepartments } from "@/lib/use-agent-departments"
import { Illustration } from "@/components/gravitre/illustration"

let generatedNodeIdCounter = 0
function nextGeneratedNodeId() {
  generatedNodeIdCounter += 1
  return `node-generated-${generatedNodeIdCounter}`
}
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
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
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { toast } from "@/components/agents/overlays/toast"
import { useNodeReliability } from "@/lib/workflows/node-reliability"

// Node types
type NodeType =
  | "agent"
  | "task"
  | "connector"
  | "tool"
  | "source"
  | "approval"
  | "decision"
  | "council"
  | "if"
  | "switch"
  | "merge"
  | "loop"
type DecisionStrategy = DecisionConfig["strategy"]
type DebateMode = NonNullable<CouncilConfig["debateMode"]>

type WorkflowNode = CanvasWorkflowNode

interface Connection {
  id: string
  from: string
  to: string
}

const LIBRARY_TABS = [
  { key: "agents", label: "Agents", title: "Agents" },
  { key: "connectors", label: "Apps", title: "Apps" },
  { key: "sources", label: "Sources", title: "Sources" },
  { key: "tools", label: "Tools", title: "Tools" },
  { key: "decisions", label: "Logic", title: "Logic & approvals" },
] as const

const stepBox = (node: WorkflowNode) => ({ ...node.position, ...nodeFootprint(node.type) })

// Metadata for routes without a persisted workflow (e.g. /workflows/new/builder)
const defaultWorkflowMeta: WorkflowMeta = {
  id: "new",
  name: "Untitled workflow",
  description: "",
  status: "draft",
}

// Legacy connector action forms; the canonical ActionSpec catalog takes precedence when loaded.
const connectorActions: Record<string, { actions: Array<{ id: string; name: string; method: string; type: string; fields: Array<{ name: string; type: string; required: boolean; placeholder?: string; options?: string[] }> }> }> = {
  salesforce: {
    actions: [
      { id: "fetch_records", name: "Fetch Records", method: "GET", type: "Read", fields: [
        { name: "object", type: "select", required: true, options: ["Account", "Contact", "Lead", "Opportunity", "Case"] },
        { name: "filter", type: "text", required: false, placeholder: "WHERE clause (optional)" },
        { name: "limit", type: "number", required: false, placeholder: "100" },
      ]},
      { id: "create_lead", name: "Create Lead", method: "POST", type: "Write", fields: [
        { name: "firstName", type: "text", required: true, placeholder: "First name" },
        { name: "lastName", type: "text", required: true, placeholder: "Last name" },
        { name: "email", type: "email", required: true, placeholder: "Email address" },
        { name: "company", type: "text", required: true, placeholder: "Company name" },
        { name: "status", type: "select", required: false, options: ["Open", "Working", "Qualified", "Unqualified"] },
      ]},
      { id: "update_contact", name: "Update Contact", method: "PATCH", type: "Write", fields: [
        { name: "contactId", type: "text", required: true, placeholder: "Contact ID" },
        { name: "fields", type: "textarea", required: true, placeholder: '{"Email": "new@email.com"}' },
      ]},
      { id: "query_object", name: "Query Object", method: "GET", type: "Read", fields: [
        { name: "soql", type: "textarea", required: true, placeholder: "SELECT Id, Name FROM Account WHERE..." },
      ]},
    ]
  },
  stripe: {
    actions: [
      { id: "create_payment", name: "Create Payment Intent", method: "POST", type: "Write", fields: [
        { name: "amount", type: "number", required: true, placeholder: "Amount in cents" },
        { name: "currency", type: "select", required: true, options: ["usd", "eur", "gbp", "jpy"] },
        { name: "description", type: "text", required: false, placeholder: "Payment description" },
      ]},
      { id: "retrieve_customer", name: "Retrieve Customer", method: "GET", type: "Read", fields: [
        { name: "customerId", type: "text", required: true, placeholder: "cus_xxx" },
      ]},
      { id: "create_invoice", name: "Create Invoice", method: "POST", type: "Write", fields: [
        { name: "customerId", type: "text", required: true, placeholder: "Customer ID" },
        { name: "autoAdvance", type: "checkbox", required: false },
        { name: "dueDate", type: "date", required: false },
      ]},
    ]
  },
  slack: {
    actions: [
      { id: "send_message", name: "Send Message", method: "POST", type: "Write", fields: [
        { name: "channel", type: "text", required: true, placeholder: "#general or @user" },
        { name: "text", type: "textarea", required: true, placeholder: "Message content..." },
        { name: "threadTs", type: "text", required: false, placeholder: "Thread timestamp (optional)" },
      ]},
      { id: "post_channel", name: "Post to Channel", method: "POST", type: "Write", fields: [
        { name: "channel", type: "select", required: true, options: ["#general", "#engineering", "#sales", "#support"] },
        { name: "blocks", type: "textarea", required: false, placeholder: "Block Kit JSON (optional)" },
      ]},
      { id: "trigger_notification", name: "Trigger Notification", method: "POST", type: "Webhook", fields: [
        { name: "webhookUrl", type: "text", required: true, placeholder: "Webhook URL" },
        { name: "payload", type: "textarea", required: true, placeholder: '{"text": "Alert!"}' },
      ]},
    ]
  },
  hubspot: {
    actions: [
      { id: "create_contact", name: "Create Contact", method: "POST", type: "Write", fields: [
        { name: "email", type: "email", required: true, placeholder: "Email address" },
        { name: "firstname", type: "text", required: false, placeholder: "First name" },
        { name: "lastname", type: "text", required: false, placeholder: "Last name" },
        { name: "company", type: "text", required: false, placeholder: "Company" },
      ]},
      { id: "get_deal", name: "Get Deal", method: "GET", type: "Read", fields: [
        { name: "dealId", type: "text", required: true, placeholder: "Deal ID" },
      ]},
      { id: "update_deal", name: "Update Deal Stage", method: "PATCH", type: "Write", fields: [
        { name: "dealId", type: "text", required: true, placeholder: "Deal ID" },
        { name: "stage", type: "select", required: true, options: ["appointmentscheduled", "qualifiedtobuy", "presentationscheduled", "decisionmakerboughtin", "contractsent", "closedwon", "closedlost"] },
      ]},
    ]
  },
  postgresql: {
    actions: [
      { id: "query", name: "Execute Query", method: "GET", type: "Read", fields: [
        { name: "sql", type: "textarea", required: true, placeholder: "SELECT * FROM users WHERE..." },
        { name: "params", type: "textarea", required: false, placeholder: '["param1", "param2"]' },
      ]},
      { id: "insert", name: "Insert Records", method: "POST", type: "Write", fields: [
        { name: "table", type: "text", required: true, placeholder: "Table name" },
        { name: "data", type: "textarea", required: true, placeholder: '[{"name": "John", "email": "john@example.com"}]' },
      ]},
      { id: "update", name: "Update Records", method: "PATCH", type: "Write", fields: [
        { name: "table", type: "text", required: true, placeholder: "Table name" },
        { name: "set", type: "textarea", required: true, placeholder: '{"status": "active"}' },
        { name: "where", type: "text", required: true, placeholder: "id = 123" },
      ]},
    ]
  },
  microsoft: {
    actions: [
      { id: "send_email", name: "Send Email", method: "POST", type: "Write", fields: [
        { name: "to", type: "email", required: true, placeholder: "Recipient email" },
        { name: "subject", type: "text", required: true, placeholder: "Email subject" },
        { name: "body", type: "textarea", required: true, placeholder: "Email body (HTML supported)" },
      ]},
      { id: "create_event", name: "Create Calendar Event", method: "POST", type: "Write", fields: [
        { name: "subject", type: "text", required: true, placeholder: "Event title" },
        { name: "start", type: "datetime-local", required: true },
        { name: "end", type: "datetime-local", required: true },
        { name: "attendees", type: "text", required: false, placeholder: "Comma-separated emails" },
      ]},
    ]
  },
}

// G1: derive the canonical invoke_tool action key (`{vendor}.{actionId}`) that the
// backend builder_sync compiles connector nodes into. Mirrors lib/connector-sdk actionKey().
function compiledActionKey(vendor?: string, selectedAction?: string): string | null {
  if (!vendor || !selectedAction) return null
  return `${vendor}.${selectedAction}`
}

// G1: is the selected action present in the local action catalog (i.e. will it
// actually compile + run rather than silently becoming a noop)?
function isActionImplemented(vendor?: string, selectedAction?: string): boolean {
  if (!vendor || !selectedAction) return false
  return !!connectorActions[vendor]?.actions.find((a) => a.id === selectedAction)
}

// Node type configs
// Node type is carried by icon + label; the icon frame stays monochrome.
const NODE_ICON_FRAME = "bg-[color:var(--g-surface-2)] border-[color:var(--g-border-default)] text-foreground"

const nodeTypeConfig: Record<NodeType, { icon: typeof Bot; color: string; label: string }> = {
  agent: { icon: Bot, color: NODE_ICON_FRAME, label: "Agent" },
  task: { icon: FileText, color: NODE_ICON_FRAME, label: "Task" },
  connector: { icon: Plug, color: NODE_ICON_FRAME, label: "Connector" },
  tool: { icon: Zap, color: NODE_ICON_FRAME, label: "Tool" },
  source: { icon: Database, color: NODE_ICON_FRAME, label: "Source" },
  approval: { icon: Shield, color: NODE_ICON_FRAME, label: "Approval" },
  decision: { icon: GitBranch, color: NODE_ICON_FRAME, label: "Decision" },
  council: { icon: Users, color: NODE_ICON_FRAME, label: "Agent Council" },
  if: { icon: Split, color: NODE_ICON_FRAME, label: "IF" },
  switch: { icon: GitBranch, color: NODE_ICON_FRAME, label: "Switch" },
  merge: { icon: GitMerge, color: NODE_ICON_FRAME, label: "Merge" },
  loop: { icon: Repeat, color: NODE_ICON_FRAME, label: "Loop" },
  }

function getNodeTypeConfig(type: string) {
  return nodeTypeConfig[type as NodeType] ?? nodeTypeConfig.task
}

// Node state visual config
const nodeStateConfig: Record<NodeState, { border: string; bg: string; animation: string }> = {
  idle: { border: "", bg: "", animation: "" },
  running: { border: "border-info", bg: "bg-info/5", animation: "" },
  success: { border: "border-success/60", bg: "", animation: "" },
  error: { border: "border-destructive", bg: "bg-destructive/5", animation: "" },
waiting: { border: "border-warning/50", bg: "bg-warning/5", animation: "opacity-60" },
  evaluating: { border: "border-[color:var(--g-signal)]", bg: "bg-[color:var(--g-signal-surface)]", animation: "animate-pulse" },
  debating: { border: "border-warning", bg: "bg-warning/5", animation: "" },
  consensus: { border: "border-success/60", bg: "bg-success/5", animation: "" },
  escalated: { border: "border-destructive", bg: "bg-destructive/5", animation: "" },
  }

// Canvas Node Component - with mobile touch support
function CanvasNode({
  node,
  isSelected,
  isConnectTarget,
  onSelect,
  onDelete,
  onDrag,
  onShowDetails,
  onConnectionDragStart,
  onConnectionDrop,
  isDraggingConnection,
  connectState = "idle",
  isMobile,
  reliabilityMessage,
  }: {
  node: WorkflowNode
  isSelected: boolean
  isConnectTarget: boolean
  onSelect: () => void
  onDelete: () => void
  onDrag: (position: { x: number; y: number }) => void
  onShowDetails: () => void
  onConnectionDragStart?: (nodeId: string, e: React.MouseEvent | React.TouchEvent) => void
  onConnectionDrop?: (nodeId: string) => void
  isDraggingConnection?: boolean
  connectState?: NodeConnectState
  isMobile?: boolean
  reliabilityMessage?: string | null
  }) {
  const config = getNodeTypeConfig(node.type)
  const accent = NODE_CATEGORY_ACCENTS[nodeCategory(node.type)].color
  const departmentOf = useAgentDepartments()
  const agentRef = node.config?.agent_id ?? node.config?.agentId
  const agentDepartment =
    node.type === "agent" && !node.config?.department && typeof agentRef === "string"
      ? departmentOf({ id: agentRef })
      : null
  const agentRole =
    node.type === "agent"
      ? agentStepRole(agentDepartment ? { ...node.config, department: agentDepartment } : node.config, node.name)
      : null
  const Icon = agentRole?.Icon ?? config.icon
  const actionName = node.selectedAction
    ? connectorActions[node.vendor || ""]?.actions.find((a) => a.id === node.selectedAction)?.name || plainLabel(node.selectedAction, "Selected action")
    : null
  const typeDetail = agentRole?.label ?? actionName
  const [isDragging, setIsDragging] = useState(false)
  const [isInteracting, setIsInteracting] = useState(false)
  const [isHovered, setIsHovered] = useState(false)
  const dragStartRef = useRef({ x: 0, y: 0, nodeX: 0, nodeY: 0 })
  const hasDraggedRef = useRef(false)
  
  const stateConfig = nodeStateConfig[node.state || "idle"]

  // Unified interaction start handler (mouse + touch)
  const handleInteractionStart = (clientX: number, clientY: number, e: React.MouseEvent | React.TouchEvent) => {
    e.preventDefault()
    e.stopPropagation()
    setIsInteracting(true)
    hasDraggedRef.current = false
    dragStartRef.current = {
      x: clientX,
      y: clientY,
      nodeX: node.position.x,
      nodeY: node.position.y,
    }
  }

  const handleMouseDown = (e: React.MouseEvent) => {
    handleInteractionStart(e.clientX, e.clientY, e)
  }

  const handleTouchStart = (e: React.TouchEvent) => {
    if (e.touches.length === 1) {
      handleInteractionStart(e.touches[0].clientX, e.touches[0].clientY, e)
    }
  }

  const handleDoubleClick = (e: React.MouseEvent) => {
    e.preventDefault()
    e.stopPropagation()
    onShowDetails()
  }

  useEffect(() => {
    if (!isInteracting) return

    const handleMove = (clientX: number, clientY: number) => {
      const dx = clientX - dragStartRef.current.x
      const dy = clientY - dragStartRef.current.y
      
      // Only count as drag if moved more than 5 pixels (10 on mobile for better UX)
      const threshold = isMobile ? 10 : 5
      if (Math.abs(dx) > threshold || Math.abs(dy) > threshold) {
        hasDraggedRef.current = true
        setIsDragging(true)
        const newX = Math.max(0, dragStartRef.current.nodeX + dx)
        const newY = Math.max(0, dragStartRef.current.nodeY + dy)
        onDrag({ x: newX, y: newY })
      }
    }

    const handleEnd = () => {
      if (!hasDraggedRef.current) {
        // This was a click/tap, not a drag - trigger select
        onSelect()
      }
      setIsDragging(false)
      setIsInteracting(false)
      hasDraggedRef.current = false
    }

    // Mouse events
    const handleGlobalMouseMove = (e: MouseEvent) => handleMove(e.clientX, e.clientY)
    const handleGlobalMouseUp = () => handleEnd()

    // Touch events
    const handleGlobalTouchMove = (e: TouchEvent) => {
      if (e.touches.length === 1) {
        e.preventDefault() // Prevent scrolling while dragging
        handleMove(e.touches[0].clientX, e.touches[0].clientY)
      }
    }
    const handleGlobalTouchEnd = () => handleEnd()

    window.addEventListener("mousemove", handleGlobalMouseMove)
    window.addEventListener("mouseup", handleGlobalMouseUp)
    window.addEventListener("touchmove", handleGlobalTouchMove, { passive: false })
    window.addEventListener("touchend", handleGlobalTouchEnd)
    window.addEventListener("touchcancel", handleGlobalTouchEnd)

    return () => {
      window.removeEventListener("mousemove", handleGlobalMouseMove)
      window.removeEventListener("mouseup", handleGlobalMouseUp)
      window.removeEventListener("touchmove", handleGlobalTouchMove)
      window.removeEventListener("touchend", handleGlobalTouchEnd)
      window.removeEventListener("touchcancel", handleGlobalTouchEnd)
    }
  }, [isInteracting, onDrag, onSelect, node.id, isMobile])

  // Show controls when selected on mobile, or on hover for desktop
  const showControls = isMobile ? isSelected : isHovered

  return (
    <div
      className={cn(
        "group/node absolute cursor-pointer transition-all duration-150 touch-none select-none",
        isSelected ? "z-20" : "z-10",
        isDragging && "cursor-grabbing z-30",
        stateConfig.animation
      )}
      data-canvas-node={node.id}
      data-node-type={node.type}
      data-selected={isSelected ? "true" : undefined}
      style={{ left: node.position.x, top: node.position.y }}
      onMouseDown={handleMouseDown}
      onTouchStart={handleTouchStart}
      onDoubleClick={handleDoubleClick}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
    >
      <div
        data-node-surface
        className={cn(
          "group relative rounded-[var(--np-radius-lg)] border shadow-[0_1px_2px_rgb(0_0_0/0.04)] transition-[border-color,background-color] duration-150",
          // Responsive width - narrower on mobile
          "w-48 p-2.5 md:w-56 md:p-3",
          nodeSurfaceClass(isSelected),
          stateConfig.border,
          stateConfig.bg,
        )}
      >
        {isSelected ? <NodeSelectionEdge /> : null}
        <NodeCategoryBar color={accent} />
        {/* Running indicator glow */}
        {node.state === "running" && (
          <div className="pointer-events-none absolute inset-x-0 top-0 h-0.5 overflow-hidden rounded-t-[var(--np-radius-lg)] bg-info/70 motion-safe:animate-pulse" />
        )}

        {/* Delete button - larger touch target on mobile, visible when selected */}
        <button
          onClick={(e) => {
            e.stopPropagation()
            onDelete()
          }}
          aria-label="Delete step"
          title="Delete step"
          className={cn(
            "absolute -right-2.5 -top-2.5 flex items-center justify-center rounded-full border border-[color:var(--g-border-strong)] bg-card text-muted-foreground transition-all hover:border-destructive hover:text-destructive",
            // 32px visual circle; the pseudo-element extends the touch target to 44px below md
            "h-8 w-8 md:h-6 md:w-6 before:absolute before:-inset-1.5 before:content-[''] md:before:inset-0",
            showControls ? "opacity-100 scale-100" : "opacity-0 scale-75 pointer-events-none"
          )}
        >
          <X className="h-4 w-4 md:h-3 md:w-3" />
        </button>

        {/* State indicator badge */}
        {node.state && node.state !== "idle" && (
          <div className="absolute -top-2.5 left-3 inline-flex items-center gap-1.5 rounded-[4px] border border-[color:var(--g-border-default)] bg-card px-1.5 py-0.5 text-[11px] font-medium capitalize text-foreground">
            <span
              aria-hidden
              className={cn(
                "size-1.5 rounded-full bg-[color:var(--g-text-muted)]",
                node.state === "running" && "bg-[color:var(--info)] motion-safe:animate-pulse",
                node.state === "success" && "bg-[color:var(--g-brand)]",
                node.state === "error" && "bg-destructive",
                node.state === "waiting" && "bg-[color:var(--g-approval)]",
              )}
            />
            {node.state}
          </div>
        )}

        {/* Node header */}
        <div className="flex items-start gap-2.5 mb-2">
          <NodeMark vendor={node.vendor} icon={Icon} tint={accent} />
          <div className="flex-1 min-w-0">
            <p className="line-clamp-2 break-words text-sm font-medium leading-5 text-foreground">{node.name}</p>
            <p className="line-clamp-2 break-words text-[11px] leading-4 text-muted-foreground" data-node-type-label>
              {actionName && !agentRole ? <span>{actionName}</span> : <>{config.label}{typeDetail ? <span> · {typeDetail}</span> : null}</>}
            </p>
            {(() => {
              const actionMeta = node.vendor
                ? connectorActions[node.vendor]?.actions.find((a) => a.id === node.selectedAction)
                : undefined
              const writeKind = classifyCanvasNodeWriteAuthority({
                type: node.type,
                vendor: node.vendor,
                selectedAction: node.selectedAction,
                compiledActionKey: compiledActionKey(node.vendor, node.selectedAction),
                httpMethod: actionMeta?.method,
              })
              if (writeKind !== "write") return null
              return (
                <span
                  className="mt-1 inline-flex items-center rounded border border-warning/30 bg-warning/10 px-1.5 py-0.5 text-[9px] font-medium text-warning"
                  title="Someone must approve this step before it changes your app"
                >
                  needs approval
                </span>
              )
            })()}
          </div>
        </div>

        {/* Description */}
        {node.description && (
          <p className="text-xs text-muted-foreground line-clamp-2 mb-2">{node.description}</p>
        )}
        {reliabilityMessage ? (
          <p
            className="mb-2 line-clamp-2 rounded border border-destructive/25 bg-destructive/5 px-1.5 py-1 text-[9px] text-destructive"
            title={reliabilityMessage}
          >
            {reliabilityMessage}
          </p>
        ) : null}

        {node.state === "error" && node.stepError ? (
          <p className="mb-2 line-clamp-2 text-[10px] text-destructive" title={node.stepError}>
            {node.stepError}
          </p>
        ) : null}

        {/* API Context - subtle metadata */}
        {node.vendor && node.selectedAction && (
          <div className="flex items-center gap-2 mb-2 text-[11px] text-muted-foreground">
            {(() => {
              const action = connectorActions[node.vendor]?.actions.find(a => a.id === node.selectedAction)
              if (!action) return null
              return (
                <>
                  <span>{action.type}</span>
                </>
              )
            })()}
          </div>
        )}

        {/* Connection indicator */}
        {node.connections.length > 0 && (
          <div className="flex items-center gap-1 text-[10px] text-muted-foreground">
            <ArrowRight className="h-3 w-3" />
            <span>{node.connections.length} connection{node.connections.length > 1 ? "s" : ""}</span>
          </div>
        )}

        <NodeHandles
          nodeId={node.id}
          nodeName={node.name}
          selected={isSelected}
          connectState={connectState}
          isDraggingConnection={isDraggingConnection}
          onConnectionDragStart={onConnectionDragStart}
          onConnectionDrop={onConnectionDrop}
        />
      </div>
    </div>
  )
}

// Diamond-shaped Decision Node Component
function DecisionNode({
  node,
  isSelected,
  isConnectTarget,
  onSelect,
  onDelete,
  onDrag,
  onShowDetails,
  onConnectionDragStart,
  onConnectionDrop,
  isDraggingConnection,
  connectState = "idle",
  }: {
  node: WorkflowNode
  isSelected: boolean
  isConnectTarget: boolean
  onSelect: () => void
  onDelete: () => void
  onDrag: (position: { x: number; y: number }) => void
  onShowDetails: () => void
  onConnectionDragStart?: (nodeId: string, e: React.MouseEvent) => void
  onConnectionDrop?: (nodeId: string) => void
  isDraggingConnection?: boolean
  connectState?: NodeConnectState
  }) {
  const [isDragging, setIsDragging] = useState(false)
  const [isMouseDown, setIsMouseDown] = useState(false)
  const [isHovered, setIsHovered] = useState(false)
  const dragStartRef = useRef({ x: 0, y: 0, nodeX: 0, nodeY: 0 })
  const hasDraggedRef = useRef(false)
  
  const stateConfig = nodeStateConfig[node.state || "idle"]
  const isEvaluating = node.state === "evaluating" || node.state === "running"
  const hasReasoning = node.decisionConfig?.reasoning

  const handleMouseDown = (e: React.MouseEvent) => {
    e.preventDefault()
    e.stopPropagation()
    setIsMouseDown(true)
    hasDraggedRef.current = false
    dragStartRef.current = {
      x: e.clientX,
      y: e.clientY,
      nodeX: node.position.x,
      nodeY: node.position.y,
    }
  }

  const handleDoubleClick = (e: React.MouseEvent) => {
    e.preventDefault()
    e.stopPropagation()
    onShowDetails()
  }

  useEffect(() => {
    if (!isMouseDown) return

    const handleGlobalMouseMove = (e: MouseEvent) => {
      const dx = e.clientX - dragStartRef.current.x
      const dy = e.clientY - dragStartRef.current.y
      
      if (Math.abs(dx) > 5 || Math.abs(dy) > 5) {
        hasDraggedRef.current = true
        setIsDragging(true)
        const newX = Math.max(0, dragStartRef.current.nodeX + dx)
        const newY = Math.max(0, dragStartRef.current.nodeY + dy)
        onDrag({ x: newX, y: newY })
      }
    }

    const handleGlobalMouseUp = () => {
      if (!hasDraggedRef.current) {
        onSelect()
      }
      setIsDragging(false)
      setIsMouseDown(false)
      hasDraggedRef.current = false
    }

    window.addEventListener("mousemove", handleGlobalMouseMove)
    window.addEventListener("mouseup", handleGlobalMouseUp)

    return () => {
      window.removeEventListener("mousemove", handleGlobalMouseMove)
      window.removeEventListener("mouseup", handleGlobalMouseUp)
    }
  }, [isMouseDown, onDrag, onSelect, node.id])

  return (
    <div
      className={cn(
        "group/node absolute cursor-pointer transition-all duration-150",
        isSelected ? "z-20" : "z-10",
        isDragging && "cursor-grabbing z-30",
        stateConfig.animation
      )}
      data-canvas-node={node.id}
      data-node-type="decision"
      data-selected={isSelected ? "true" : undefined}
      style={{ left: node.position.x, top: node.position.y }}
      onMouseDown={handleMouseDown}
      onDoubleClick={handleDoubleClick}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
    >
      {/* Diamond shape container */}
      <div className="relative w-48 flex flex-col items-center">
        <button
          onClick={(e) => {
            e.stopPropagation()
            onDelete()
          }}
          aria-label="Delete step"
          title="Delete step"
          className="absolute right-0 top-0 z-20 flex h-6 w-6 before:absolute before:-inset-2.5 before:content-[''] md:before:inset-0 items-center justify-center rounded-full border border-[color:var(--g-border-strong)] bg-card text-muted-foreground opacity-0 transition-opacity hover:border-destructive hover:text-destructive focus-visible:opacity-100 group-hover/node:opacity-100"
        >
          <X className="h-3 w-3" />
        </button>
        {/* Evaluating/Running indicator */}
        {isEvaluating && (
          <div className="absolute -top-8 left-1/2 -translate-x-1/2 flex items-center gap-1.5 px-2 py-1 rounded-[5px] border border-[color:var(--g-border-default)] bg-card">
            <Loader2 className="h-3 w-3 text-[color:var(--info)] animate-spin" />
            <span className="text-[11px] font-medium text-foreground">Evaluating…</span>
          </div>
        )}

        {/* AI Reasoning badge */}
        {hasReasoning && !isEvaluating && (
          <div className="absolute -top-8 left-1/2 -translate-x-1/2 flex items-center gap-1.5 px-2 py-1 rounded-[5px] border border-[color:var(--g-border-default)] bg-card">
            <GitBranch className="h-3 w-3 text-[color:var(--g-intelligence-bright)]" />
            <span className="font-mono text-[11px] font-medium text-foreground">
              {node.decisionConfig?.reasoning?.confidence}% confidence
            </span>
          </div>
        )}
        
        {/* Diamond shape */}
        <div
          className={cn(
            "relative w-32 h-32 transform rotate-45 rounded-lg border transition-[border-color,background-color] duration-150",
            nodeSurfaceClass(isSelected),
            stateConfig.border || "",
            stateConfig.bg || "",
          )}
        >
          {/* Inner content - counter-rotate to be upright */}
          <div className="absolute inset-0 flex flex-col items-center justify-center -rotate-45">
            <div
              className={cn(
                "flex h-10 w-10 items-center justify-center rounded-md transition-all",
                "text-foreground",
              )}
            >
              <GitBranch
                className={cn("h-5 w-5", isEvaluating && "animate-pulse")}
                style={{ color: NODE_CATEGORY_ACCENTS.logic.color }}
              />
            </div>
          </div>

          {/* Corners of the rotated square are the diamond's tips */}
          {(["-top-3 -left-3", "-top-3 -right-3", "-bottom-3 -right-3", "-bottom-3 -left-3"] as const).map((position) => (
            <div
              key={position}
              role="button"
              tabIndex={0}
              aria-label={`Connect from ${node.name}`}
              data-connect-state={connectState}
              onMouseDown={(e) => onConnectionDragStart?.(node.id, e)}
              onMouseUp={() => isDraggingConnection && onConnectionDrop?.(node.id)}
              title={connectState === "invalid" ? "Already connected" : "Drag to connect"}
              className={cn(
                "group/handle absolute z-10 flex h-6 w-6 items-center justify-center rounded-full outline-none",
                position,
                connectState === "invalid" ? "cursor-not-allowed" : "cursor-crosshair",
              )}
            >
              <span aria-hidden className={handleDotClass(connectState, isSelected)} />
            </div>
          ))}
        </div>

        {/* Node label below diamond */}
        <div className="mt-8 max-w-[180px] rounded-[4px] bg-[color:var(--g-canvas)] px-1.5 py-0.5 text-center">
          <p className="text-sm font-medium text-foreground truncate">{node.name}</p>
          <p className="text-[11px] text-muted-foreground" data-node-type-label>
            Decision
            {node.outputPaths?.length ? <span> · {node.outputPaths.length} paths</span> : null}
          </p>
          {node.description && (
            <p className="text-[10px] text-muted-foreground mt-0.5 line-clamp-1">{node.description}</p>
          )}
        </div>

        {/* Output paths indicators */}
        {node.outputPaths && node.outputPaths.length > 0 && (
          <div className="mt-1 flex max-w-[180px] flex-wrap justify-center gap-1 rounded-[4px] bg-[color:var(--g-canvas)] px-1 py-0.5">
            {node.outputPaths.map((path, idx) => (
              <span
                key={path.id}
                className={cn(
                  "px-1.5 py-0.5 rounded text-[9px] font-medium border",
                  node.decisionConfig?.reasoning?.chosenPath === path.id
                    ? "bg-success/20 border-success/40 text-success"
                    : "bg-muted/50 border-border text-muted-foreground"
                )}
              >
                {path.label}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

// Library Panel Item
function LibraryItem({
  name,
  description,
  icon: Icon,
  vendor,
  nodeType,
  dragPayload,
  onAdd,
}: {
  name: string
  description?: string
  icon?: typeof Bot
  vendor?: string
  nodeType: NodeType
  dragPayload?: Record<string, unknown>
  onAdd: () => void
}) {
  return (
    <button
      draggable
      onDragStart={(e) => {
        e.dataTransfer.setData(
          "application/gravitre-node",
          JSON.stringify({
            type: nodeType,
            name,
            description,
            vendor,
            ...(dragPayload || {}),
          }),
        )
        e.dataTransfer.effectAllowed = "copy"
      }}
      onClick={onAdd}
      className="w-full flex items-center gap-2.5 p-2 rounded-md hover:bg-secondary/50 transition-colors text-left group cursor-grab active:cursor-grabbing"
    >
{vendor ? (
  <ConnectorIcon vendor={vendor} size="sm" showStatusIndicator={false} />
  ) : Icon ? (
        <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded bg-muted">
          <Icon className="h-3.5 w-3.5 text-muted-foreground" />
        </div>
      ) : null}
      <div className="flex-1 min-w-0">
        <p className="text-xs font-medium text-foreground truncate">{name}</p>
        {description && <p className="text-[10px] text-muted-foreground truncate">{description}</p>}
      </div>
      <Plus className="h-3.5 w-3.5 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity" />
    </button>
  )
}

// AI Reasoning Panel - Expandable component showing decision reasoning
function AIReasoningPanel({
  reasoning,
  isExpanded,
  onToggle,
  onFeedback,
}: {
  reasoning: DecisionConfig["reasoning"]
  isExpanded: boolean
  onToggle: () => void
  onFeedback?: (correct: boolean) => void
}) {
  if (!reasoning) return null

  return (
    <div className={cn(
      "rounded-lg border transition-all duration-300",
      "bg-[color:var(--g-emerald-pale)]",
      "border-success/20"
    )}>
      {/* Header - always visible */}
      <button
        onClick={onToggle}
        className="w-full flex items-center justify-between p-3 hover:bg-muted/50 transition-colors"
      >
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-success/20">
            <GitBranch className="h-4 w-4 text-[color:var(--g-emerald-deep)]" />
          </div>
          <div className="text-left">
            <p className="text-xs font-medium text-[color:var(--g-emerald-deep)]">Decision resolved</p>
            <p className="text-[10px] text-muted-foreground">
              {reasoning.confidence}% confidence
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <div className="px-2 py-0.5 rounded-full bg-success/20 text-[10px] font-medium text-success">
            {reasoning.chosenPath}
          </div>
          <ChevronDown className={cn(
            "h-4 w-4 text-muted-foreground transition-transform",
            isExpanded && "rotate-180"
          )} />
        </div>
      </button>

      {/* Expanded content */}
      {isExpanded && (
        <div className="px-3 pb-3 space-y-3 border-t border-success/10">
          {/* Summary */}
          <div className="pt-3">
            <p className="text-xs text-muted-foreground">{reasoning.summary}</p>
          </div>

          {/* Confidence meter */}
          <div>
            <div className="flex items-center justify-between mb-1">
              <span className="text-xs text-muted-foreground">Confidence</span>
              <span className="text-xs font-mono text-success">{reasoning.confidence}%</span>
            </div>
            <div className="h-1.5 bg-muted rounded-full overflow-hidden">
              <div 
                className="h-full bg-[color:var(--g-brand)] transition-all"
                style={{ width: `${reasoning.confidence}%` }}
              />
            </div>
          </div>

          {/* Key factors */}
          <div>
            <p className="text-xs text-muted-foreground mb-2">Key factors</p>
            <div className="space-y-1.5">
              {reasoning.factors?.map((factor, i) => (
                <div key={i} className="flex items-start gap-2 text-xs">
                  <CheckCircle className="h-3.5 w-3.5 text-success mt-0.5 shrink-0" />
                  <span className="text-foreground">{factor}</span>
                </div>
              ))}
            </div>
          </div>

          {/* Rejected paths */}
          {reasoning.rejectedPaths && reasoning.rejectedPaths.length > 0 && (
            <div>
              <p className="text-xs text-muted-foreground mb-2">Alternatives considered</p>
              <div className="flex flex-wrap gap-1.5">
                {reasoning.rejectedPaths.map((path, i) => (
                  <span
                    key={i}
                    className="px-2 py-0.5 rounded text-[10px] bg-muted/50 text-muted-foreground line-through"
                  >
                    {path}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Feedback buttons */}
          {onFeedback && (
            <div className="flex items-center gap-2 pt-2 border-t border-border/50">
              <span className="text-[10px] text-muted-foreground">Was this correct?</span>
              <div className="flex gap-1 ml-auto">
                <button
                  onClick={() => onFeedback(true)}
                  className="flex items-center gap-1 px-2 py-1 rounded text-[10px] bg-success/10 text-success hover:bg-success/20 transition-colors"
                >
                  <ThumbsUp className="h-3 w-3" />
                  Yes
                </button>
                <button
                  onClick={() => onFeedback(false)}
                  className="flex items-center gap-1 px-2 py-1 rounded text-[10px] bg-destructive/10 text-destructive hover:bg-destructive/20 transition-colors"
                >
                  <ThumbsDown className="h-3 w-3" />
                  No
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// Decision Summary Toast - Shows decision result notification
function DecisionSummaryToast({
  nodeName,
  chosenPath,
  confidence,
  onClose,
}: {
  nodeName: string
  chosenPath: string
  confidence: number
  onClose: () => void
}) {
  return (
    <div className="fixed bottom-4 right-4 z-50 animate-in slide-in-from-bottom-2 fade-in">
      <div className="flex items-start gap-3 p-4 rounded-lg bg-card border border-success/30 shadow-md max-w-sm">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-success/20 shrink-0">
          <GitBranch className="h-4 w-4 text-success" />
        </div>
        <div className="flex-1 min-w-0">
          <p className="text-sm font-medium text-foreground">AI Decision Complete</p>
          <p className="text-xs text-muted-foreground mt-0.5">
            <span className="text-success font-medium">{nodeName}</span> selected{" "}
            <span className="text-foreground font-medium">{chosenPath}</span>
          </p>
          <div className="flex items-center gap-2 mt-2">
            <div className="flex-1 h-1 bg-muted rounded-full overflow-hidden">
              <div 
                className="h-full bg-success"
                style={{ width: `${confidence}%` }}
              />
            </div>
            <span className="text-[10px] text-success font-mono">{confidence}%</span>
          </div>
        </div>
        <button
          onClick={onClose}
          aria-label="Close"
          className="p-1 text-muted-foreground hover:text-foreground transition-colors"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
    </div>
  )
}

// Dynamic Form Field Component
function DynamicFormField({
  field,
  value,
  onChange,
}: {
  field: { name: string; type: string; required: boolean; placeholder?: string; options?: string[] }
  value: string
  onChange: (value: string) => void
}) {
  const inputClass = "w-full h-9 rounded-md border border-border bg-secondary px-3 text-sm focus:outline-none focus:ring-1 focus:ring-ring"
  
  return (
    <div>
      <FieldLabel required={field.required}>
        {field.name.replace(/([A-Z])/g, ' $1').replace(/^./, s => s.toUpperCase())}
      </FieldLabel>

      {field.type === "select" && field.options && (
        <select
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className={inputClass}
        >
          <option value="">Select...</option>
          {field.options.map((opt) => (
            <option key={opt} value={opt}>{opt}</option>
          ))}
        </select>
      )}
      
      {field.type === "textarea" && (
        <textarea
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={field.placeholder}
          className="w-full h-24 rounded-md border border-border bg-secondary px-3 py-2 text-sm font-mono resize-none focus:outline-none focus:ring-1 focus:ring-ring"
        />
      )}
      
      {field.type === "checkbox" && (
        <div className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={value === "true"}
            onChange={(e) => onChange(e.target.checked ? "true" : "false")}
            className="rounded border-border"
          />
          <span className="text-sm text-muted-foreground">{field.placeholder || "Enable"}</span>
        </div>
      )}
      
      {["text", "email", "number", "date", "datetime-local"].includes(field.type) && (
        <Input
          type={field.type}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={field.placeholder}
          className="h-9 text-sm bg-secondary border-border"
        />
      )}
      
      {field.placeholder && field.type !== "checkbox" && (
        <p className="text-[10px] text-muted-foreground mt-1">{field.placeholder}</p>
      )}
    </div>
  )
}

// Agent Council Node Component - Multi-agent collaboration.
// Rectangular group node in the same family as every other step; the group
// is carried by one glyph, a participant count and an inner participant row.
const COUNCIL_METHOD_LABEL: Record<NonNullable<CouncilConfig["debateMode"]>, string> = {
  consensus: "Consensus required",
  majority: "Majority vote",
  "lead-decides": "Lead agent decides",
  "human-approval": "Human approval",
  "risk-escalation": "Risk escalation",
}

function AgentCouncilNode({
  node,
  isSelected,
  isConnectTarget,
  onSelect,
  onDelete,
  onDrag,
  onShowDetails,
  onViewDebate,
  onConnectionDragStart,
  onConnectionDrop,
  isDraggingConnection,
  connectState = "idle",
  }: {
  node: WorkflowNode
  isSelected: boolean
  isConnectTarget: boolean
  onSelect: () => void
  onDelete: () => void
  onDrag: (position: { x: number; y: number }) => void
  onShowDetails: () => void
  onViewDebate?: () => void
  onConnectionDragStart?: (nodeId: string, e: React.MouseEvent) => void
  onConnectionDrop?: (nodeId: string) => void
  isDraggingConnection?: boolean
  connectState?: NodeConnectState
  }) {
  const [isDragging, setIsDragging] = useState(false)
  const [isMouseDown, setIsMouseDown] = useState(false)
  const [isHovered, setIsHovered] = useState(false)
  const dragStartRef = useRef({ x: 0, y: 0, nodeX: 0, nodeY: 0 })
  const hasDraggedRef = useRef(false)

  const agents = node.councilConfig?.participatingAgents || []
  const isDebating = node.state === "debating"
  const hasConsensus = node.state === "consensus"
  const isEscalated = node.state === "escalated"
  const stateConfig = nodeStateConfig[node.state || "idle"]
  const method = node.councilConfig?.debateMode ? COUNCIL_METHOD_LABEL[node.councilConfig.debateMode] : null
  const evidenceCount = node.councilConfig?.evidenceSources?.length ?? 0
  const visibleAgents = agents.slice(0, 3)

  const handleMouseDown = (e: React.MouseEvent) => {
    e.preventDefault()
    e.stopPropagation()
    setIsMouseDown(true)
    hasDraggedRef.current = false
    dragStartRef.current = {
      x: e.clientX,
      y: e.clientY,
      nodeX: node.position.x,
      nodeY: node.position.y,
    }
  }

  const handleDoubleClick = (e: React.MouseEvent) => {
    e.preventDefault()
    e.stopPropagation()
    onShowDetails()
  }

  useEffect(() => {
    if (!isMouseDown) return

    const handleGlobalMouseMove = (e: MouseEvent) => {
      const dx = e.clientX - dragStartRef.current.x
      const dy = e.clientY - dragStartRef.current.y

      if (Math.abs(dx) > 5 || Math.abs(dy) > 5) {
        hasDraggedRef.current = true
        setIsDragging(true)
        const newX = Math.max(0, dragStartRef.current.nodeX + dx)
        const newY = Math.max(0, dragStartRef.current.nodeY + dy)
        onDrag({ x: newX, y: newY })
      }
    }

    const handleGlobalMouseUp = () => {
      if (!hasDraggedRef.current) {
        onSelect()
      }
      setIsDragging(false)
      setIsMouseDown(false)
      hasDraggedRef.current = false
    }

    window.addEventListener("mousemove", handleGlobalMouseMove)
    window.addEventListener("mouseup", handleGlobalMouseUp)

    return () => {
      window.removeEventListener("mousemove", handleGlobalMouseMove)
      window.removeEventListener("mouseup", handleGlobalMouseUp)
    }
  }, [isMouseDown, onDrag, onSelect, node.id])

  return (
    <div
      className={cn(
        "group/node absolute cursor-pointer select-none transition-all duration-150",
        isSelected ? "z-20" : "z-10",
        isDragging && "cursor-grabbing z-30"
      )}
      data-canvas-node={node.id}
      data-node-type="council"
      data-selected={isSelected ? "true" : undefined}
      style={{ left: node.position.x, top: node.position.y }}
      onMouseDown={handleMouseDown}
      onDoubleClick={handleDoubleClick}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
    >
      <div
        data-node-surface
        className={cn(
          "relative w-64 rounded-[var(--np-radius-lg)] border p-3 shadow-[0_1px_2px_rgb(0_0_0/0.04)] transition-[border-color,background-color] duration-150",
          nodeSurfaceClass(isSelected),
          stateConfig.border,
          stateConfig.bg,
        )}
      >
        {isSelected ? <NodeSelectionEdge /> : null}
        <NodeCategoryBar color={NODE_CATEGORY_ACCENTS.ai.color} />
        {isDebating || node.state === "running" ? (
          <div className="pointer-events-none absolute inset-x-0 top-0 h-0.5 overflow-hidden rounded-t-[var(--np-radius-lg)] bg-[color:var(--g-brand)] motion-safe:animate-pulse" />
        ) : null}

        {isHovered && (
          <button
            onClick={(e) => {
              e.stopPropagation()
              onDelete()
            }}
            aria-label="Delete step"
            title="Delete step"
            className="absolute -right-2.5 -top-2.5 z-20 flex h-6 w-6 before:absolute before:-inset-2.5 before:content-[''] md:before:inset-0 items-center justify-center rounded-full border border-[color:var(--g-border-strong)] bg-card text-muted-foreground transition-colors hover:border-destructive hover:text-destructive"
          >
            <X className="h-3 w-3" />
          </button>
        )}

        {/* Header: group glyph, title, type · participant count */}
        <div className="flex items-start gap-2.5">
          <NodeMark icon={Users} tint={NODE_CATEGORY_ACCENTS.ai.color} />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium leading-5 text-foreground">{node.name}</p>
            <p className="truncate text-[11px] leading-4 text-muted-foreground" data-node-type-label>
              Agent Council · {agents.length} {agents.length === 1 ? "agent" : "agents"}
            </p>
          </div>
          {isDebating || hasConsensus || isEscalated ? (
            <span
              className={cn(
                "shrink-0 rounded-[4px] border px-1.5 py-0.5 text-[10px] font-medium",
                isDebating && "border-[color:var(--g-brand-border)] text-foreground",
                hasConsensus && "border-success/30 text-success",
                isEscalated && "border-destructive/30 text-destructive",
              )}
            >
              {isDebating ? "Evaluating" : hasConsensus ? "Consensus" : "Escalated"}
            </span>
          ) : null}
        </div>

        {/* Participants: role glyph, name, role — real assigned agents only */}
        {agents.length > 0 ? (
          <ul
            className="mt-2.5 space-y-1 border-t border-[color:var(--g-border-default)] pt-2"
            aria-label={`${agents.length} participating agents`}
            data-council-participants
          >
            {visibleAgents.map((agent) => {
              const role = agentStepRole({ role: agent.role }, agent.name)
              const RoleIcon = role.Icon
              return (
                <li key={agent.id} className="flex min-w-0 items-center gap-2 text-[11.5px] leading-4">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-[4px] border border-[color:var(--g-border-default)] bg-[color:var(--g-surface-2)] dark:border-[color:var(--graphite-700)]">
                    <RoleIcon className="h-3 w-3 text-[color:var(--g-text-secondary)]" strokeWidth={1.75} aria-hidden />
                  </span>
                  <span className="min-w-0 flex-1 truncate font-medium text-foreground">{agentDisplayName(agent.name)}</span>
                  {agent.role ? <span className="max-w-[40%] shrink-0 truncate text-muted-foreground">{agent.role}</span> : null}
                </li>
              )
            })}
            {agents.length > visibleAgents.length ? (
              <li className="pl-7 text-[11px] text-muted-foreground">+{agents.length - visibleAgents.length} more</li>
            ) : null}
          </ul>
        ) : (
          <p className="mt-2.5 border-t border-[color:var(--g-border-default)] pt-2 text-[11px] text-muted-foreground">
            No agents assigned
          </p>
        )}

        {/* Coordination metadata */}
        {method || evidenceCount > 0 || ((isDebating || hasConsensus || isEscalated) && onViewDebate) ? (
          <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <span className="truncate">
              {[method, evidenceCount > 0 ? `${evidenceCount} evidence ${evidenceCount === 1 ? "source" : "sources"}` : null]
                .filter(Boolean)
                .join(" · ")}
            </span>
            {(isDebating || hasConsensus || isEscalated) && onViewDebate ? (
              <button
                onClick={(e) => {
                  e.stopPropagation()
                  onViewDebate()
                }}
                className="flex shrink-0 items-center gap-1 rounded-[4px] border border-[color:var(--g-border-strong)] px-1.5 py-0.5 text-[10px] text-foreground transition-colors hover:bg-[color:var(--g-surface-2)]"
              >
                <MessageSquare className="h-3 w-3" aria-hidden />
                View debate
              </button>
            ) : null}
          </div>
        ) : null}

        <NodeHandles
          nodeId={node.id}
          nodeName={node.name}
          selected={isSelected}
          connectState={connectState}
          isDraggingConnection={isDraggingConnection}
          onConnectionDragStart={onConnectionDragStart as ((nodeId: string, e: React.MouseEvent | React.TouchEvent) => void) | undefined}
          onConnectionDrop={onConnectionDrop}
        />
      </div>
    </div>
  )
}

// Multi-Agent Debate View Dialog
function DebateViewDialog({
  open,
  onOpenChange,
  node,
  onAcceptDecision,
  onOverrideDecision,
  onRequestMoreEvidence,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  node: WorkflowNode | null
  onAcceptDecision?: () => void
  onOverrideDecision?: () => void
  onRequestMoreEvidence?: () => void
}) {
  if (!node || node.type !== "council") return null

  const agents = node.councilConfig?.participatingAgents || []
  const debate = node.councilConfig?.debate
  const finalDecision = node.councilConfig?.finalDecision
  const isDebating = node.state === "debating"
  const hasConsensus = node.state === "consensus"

  const contributions = debate?.contributions ?? []
  const disagreements = debate?.disagreements ?? []
  const timeline = debate?.timeline ?? []

  const getAgentById = (id: string) => agents.find(a => a.id === id)
  const getAgentColor = (index: number) => {
    const colors = ["bg-[color:var(--g-frame)]", "bg-foreground/70"]
    return colors[index % colors.length]
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl max-h-[85vh] overflow-hidden flex flex-col">
        <DialogHeader>
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-full bg-warning/20">
              <Users className="h-5 w-5 text-warning" />
            </div>
            <div>
              <DialogTitle className="text-lg">{node.name}</DialogTitle>
              <DialogDescription className="text-sm">
                {isDebating ? "Council is evaluating..." : hasConsensus ? "Consensus reached" : "Multi-agent debate view"}
              </DialogDescription>
            </div>
            {isDebating && (
              <Badge variant="outline" className="ml-auto bg-warning/10 text-warning border-warning/30 animate-pulse">
                Debating...
              </Badge>
            )}
            {hasConsensus && (
              <Badge variant="outline" className="ml-auto bg-success/10 text-success border-success/30">
                Consensus
              </Badge>
            )}
          </div>
        </DialogHeader>

        <div className="flex-1 overflow-y-auto space-y-6 py-4">
          {/* Debate Timeline */}
          <div className="px-1">
            <h4 className="text-xs font-medium text-muted-foreground mb-3">Debate timeline</h4>
            {!timeline.length ? <p className="text-sm text-muted-foreground">No debate timeline was reported.</p> : null}
            <div className="flex items-center gap-2">
              {timeline.map((step, idx) => (
                <div key={idx} className="flex items-center gap-2 flex-1">
                  <div className={cn(
                    "flex items-center justify-center h-6 w-6 rounded-full text-[10px] font-medium",
                    step.status === "complete" && "bg-success text-success-foreground",
                    step.status === "active" && "bg-warning text-warning-foreground animate-pulse",
                    step.status === "pending" && "bg-secondary text-muted-foreground"
                  )}>
                    {step.status === "complete" ? <CheckCircle className="h-3.5 w-3.5" /> : idx + 1}
                  </div>
                  <span className={cn(
                    "text-[10px] truncate",
                    step.status === "complete" && "text-success",
                    step.status === "active" && "text-warning",
                    step.status === "pending" && "text-muted-foreground"
                  )}>
                    {step.step}
                  </span>
                  {idx < timeline.length - 1 && (
                    <div className={cn(
                      "flex-1 h-0.5 rounded",
                      step.status === "complete" ? "bg-success/50" : "bg-border"
                    )} />
                  )}
                </div>
              ))}
            </div>
          </div>

          {/* Agent Contributions */}
          <div>
            <h4 className="text-xs font-medium text-muted-foreground mb-3">Agent contributions</h4>
            <div className="grid gap-3">
              {!contributions.length ? <p className="text-sm text-muted-foreground">No agent contributions were reported.</p> : null}
              {contributions.map((contribution, idx) => {
                const agent = getAgentById(contribution.agentId) || agents[idx]
                if (!agent) return null
                return (
                  <div key={contribution.agentId} className="p-4 rounded-lg bg-secondary/30 border border-border">
                    <div className="flex items-start gap-3">
                      <div className={cn(
                        "h-10 w-10 rounded-full flex items-center justify-center text-sm font-bold text-background",
                        getAgentColor(idx)
                      )}>
                        {agent.name.charAt(0)}
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 mb-1">
                          <span className="font-medium text-sm text-foreground">{agentDisplayName(agent.name)}</span>
                          <Badge variant="outline" className="text-[9px] py-0 h-4">{agent.role}</Badge>
                          <Badge 
                            variant="outline" 
                            className={cn(
                              "ml-auto text-[10px]",
                              contribution.position.toLowerCase().includes("approve") 
                                ? "bg-success/10 text-success border-success/30"
                                : contribution.position.toLowerCase().includes("reject")
                                ? "bg-destructive/10 text-destructive border-destructive/30"
                                : "bg-warning/10 text-warning border-warning/30"
                            )}
                          >
                            {contribution.position}
                          </Badge>
                        </div>
                        <p className="text-xs text-muted-foreground mb-2">{contribution.reasoning}</p>
                        <div className="flex items-center gap-3">
                          <div className="flex items-center gap-1.5">
                            <Gauge className="h-3 w-3 text-muted-foreground" />
                            <span className="text-[10px] text-muted-foreground">
                              {Math.round(contribution.confidence)}% confident
                            </span>
                          </div>
                          <div className="flex items-center gap-1">
                            <Database className="h-3 w-3 text-muted-foreground" />
                            <span className="text-[10px] text-muted-foreground">
                              {contribution.evidenceUsed?.join(", ")}
                            </span>
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          </div>

          {/* Disagreements */}
          {disagreements.length > 0 && (
            <div>
              <h4 className="text-xs font-medium text-muted-foreground mb-3 flex items-center gap-2">
                <AlertTriangle className="h-3.5 w-3.5 text-warning" />
                Disagreements detected
              </h4>
              <div className="space-y-2">
                {disagreements.map((disagreement, idx) => {
                  const conflictingAgents = disagreement.agentIds.map(id => getAgentById(id)).filter(Boolean)
                  return (
                    <div key={idx} className="p-3 rounded-lg bg-warning/5 border border-warning/20">
                      <div className="flex items-center gap-2 mb-1">
                        {conflictingAgents.map((agent, agentIdx) => (
                          <span key={agent?.id} className="text-xs font-medium text-foreground">
                            {agentDisplayName(agent?.name)}{agentIdx < conflictingAgents.length - 1 && " vs "}
                          </span>
                        ))}
                      </div>
                      <p className="text-xs text-warning">{disagreement.topic}</p>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          {/* Final Decision Summary */}
          {finalDecision && (
            <div className="p-4 rounded-lg bg-success/5 border border-success/30">
              <div className="flex items-center gap-2 mb-3">
                <CheckCircle className="h-5 w-5 text-success" />
                <h4 className="font-medium text-foreground">Final decision</h4>
                <Badge variant="outline" className="ml-auto bg-success/10 text-success border-success/30">
                  {finalDecision.confidence}% confidence
                </Badge>
              </div>
              <div className="text-lg font-semibold text-foreground mb-2">
                {finalDecision.recommendation}
              </div>
              <p className="text-sm text-muted-foreground mb-3">
                Method: {finalDecision.method?.replace("-", " ")}
              </p>
              {finalDecision.keyReasons && (
                <div className="space-y-1 mb-3">
                  {finalDecision.keyReasons.map((reason, i) => (
                    <div key={i} className="flex items-center gap-2 text-sm text-foreground">
                      <CheckCircle className="h-3.5 w-3.5 text-success shrink-0" />
                      {reason}
                    </div>
                  ))}
                </div>
              )}
              {finalDecision.dissentingOpinions && finalDecision.dissentingOpinions.length > 0 && (
                <div className="pt-3 border-t border-warning/20">
                  <p className="text-xs text-warning mb-2">Dissenting opinions:</p>
                  {finalDecision.dissentingOpinions.map((dissent, i) => {
                    const agent = getAgentById(dissent.agentId)
                    return (
                      <div key={i} className="text-sm text-muted-foreground">
                        <span className="font-medium">{agentDisplayName(agent?.name)}:</span> {dissent.opinion}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Action buttons */}
        {(hasConsensus || finalDecision) && (
          <div className="flex items-center gap-2 pt-4 border-t border-border">
            <Button 
              variant="default" 
              className="flex-1 gap-2 bg-success text-success-foreground hover:bg-success/90"
              onClick={onAcceptDecision}
            >
              <CheckCircle className="h-4 w-4" />
              Finish review
            </Button>
            <Button 
              variant="outline" 
              className="gap-2"
              onClick={onOverrideDecision}
            >
              <RotateCcw className="h-4 w-4" />
              Override
            </Button>
            <Button 
              variant="outline" 
              className="gap-2"
              onClick={onRequestMoreEvidence}
            >
              <FileSearch className="h-4 w-4" />
              More evidence
            </Button>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}

// Config Panel - Sheet-based with connector intelligence
const FALLBACK_COUNCIL_PERSONAS = [
  { id: "analyst", name: "Research Analyst", role: "Data analysis & insights", style: "analytical" },
  { id: "validator", name: "Data Validator", role: "Quality & accuracy", style: "cautious" },
  { id: "compliance", name: "Compliance Reviewer", role: "Risk & policy", style: "cautious" },
  { id: "content", name: "Content Writer", role: "Communication", style: "creative" },
  { id: "sales", name: "Sales Strategist", role: "Revenue & engagement", style: "fast" },
  { id: "finance", name: "Finance Reviewer", role: "Cost & ROI", style: "analytical" },
  { id: "support", name: "Customer Support", role: "Customer satisfaction", style: "cautious" },
  { id: "legal", name: "Legal/Risk Reviewer", role: "Compliance & risk", style: "cautious" },
] as const

function FieldLabel({
  children,
  required,
  htmlFor,
}: {
  children: ReactNode
  required?: boolean
  htmlFor?: string
}) {
  return (
    <label
      htmlFor={htmlFor}
      className="text-xs font-medium text-muted-foreground mb-1.5 flex items-center gap-2"
    >
      <span>{children}</span>
      <span
        className={cn(
          "font-normal text-[11px]",
          required ? "text-[color:var(--g-text-secondary)]" : "text-muted-foreground",
        )}
      >
        {required ? "Required" : "Optional"}
      </span>
    </label>
  )
}

function ConfigPanel({
  node,
  onClose,
  onUpdate,
  onDuplicate,
  onDelete,
  orgAgents = [],
  orgConnectors = [],
  actionCatalog = null,
  lastRunId = null,
  inline = false,
  allNodes = [],
}: {
  node: WorkflowNode | null
  onClose: () => void
  onUpdate: (updates: Partial<WorkflowNode>) => void
  onDuplicate?: () => void
  onDelete?: () => void
  orgAgents?: BuilderOrgAgent[]
  orgConnectors?: Connector[]
  actionCatalog?: ConnectorActionCatalogResponse | null
  lastRunId?: string | null
  /** Render docked inside the builder inspector instead of as a modal sheet. */
  inline?: boolean
  /** Every canvas node, for branch targets and step-output field suggestions. */
  allNodes?: WorkflowNode[]
}) {
  const [formValues, setFormValues] = useState<Record<string, string>>({})
  const [showDecisionHelp, setShowDecisionHelp] = useState(true)
  
  useEffect(() => {
    // Reset form values when node changes
    const timer = setTimeout(() => setFormValues({}), 0)
    return () => clearTimeout(timer)
  }, [node?.id])

  useEffect(() => {
    const timer = setTimeout(() => setShowDecisionHelp(true), 0)
    return () => clearTimeout(timer)
  }, [node?.id])

  // Heal connector nodes that have action/connector in config but missing top-level vendor.
  useEffect(() => {
    if (!node || node.type !== "connector") return
    const bind = resolveConnectorBind({
      vendor: node.vendor,
      selectedAction: node.selectedAction,
      config: node.config,
    })
    if (!bind.vendor || !bind.action) return
    const needsHeal =
      node.vendor !== bind.vendor ||
      node.selectedAction !== bind.selectedAction ||
      node.config?.action !== bind.action ||
      node.config?.tool_action !== bind.action
    if (!needsHeal) return
    const timer = setTimeout(() => {
      onUpdate({
        vendor: bind.vendor,
        selectedAction: bind.selectedAction,
        config: connectorConfigWithBind(node.config, bind),
      })
    }, 0)
    return () => clearTimeout(timer)
  }, [node, onUpdate])
  
  // Escape key handler
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && node) {
        onClose()
      }
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [node, onClose])
  
  if (!node) return null

  const config = getNodeTypeConfig(node.type)
  const Icon = config.icon
  const readiness = evaluateNodeReadiness(node)
  const decisionStrategy = node.decisionConfig?.strategy || "ai-assisted"
  const pathConditionsVisible = showPathConditions(decisionStrategy)

  const connectorBind = resolveConnectorBind({
    vendor: node.vendor,
    selectedAction: node.selectedAction,
    config: node.config,
  })
  const boundVendor = connectorBind.vendor
  const boundActionId = connectorBind.selectedAction

  const catalogVendor = actionCatalog?.vendors?.find((v) => v.vendor === boundVendor)
  const catalogActions: ConnectorActionDefinition[] = catalogVendor ? allActions(catalogVendor) : []
  const legacyActions = boundVendor ? connectorActions[boundVendor]?.actions || [] : []
  const availableCatalogActions = catalogActions.length
    ? catalogActions
    : legacyActions.map((a) => ({
        id: a.id,
        tool: compiledConnectorAction(boundVendor, a.id) || a.id,
        name: a.name,
        description: a.name,
        tier: "v2" as const,
        kind: (a.type === "Read" ? "read" : "write") as "read" | "write",
        scopes: [],
        implemented: true,
      }))
  const selectedCatalogAction = availableCatalogActions.find(
    (a) => a.id === boundActionId || a.tool === connectorBind.action || a.tool.endsWith(`.${boundActionId}`),
  )
  const availableActions = legacyActions
  const selectedAction = availableActions.find((a) => a.id === boundActionId)

  const liveConnector =
    orgConnectors.find((c) => c.vendor === boundVendor && isUsableConnectorStatus(c.status)) ||
    orgConnectors.find((c) => c.vendor === boundVendor)
  const connectorStatus: "connected" | "disconnected" | "error" = liveConnector
    ? isUsableConnectorStatus(liveConnector.status)
      ? "connected"
      : liveConnector.status === "error"
        ? "error"
        : "disconnected"
    : "disconnected"

  const vendorOptions = (() => {
    const fromLive = orgConnectors.map((c) => ({
      vendor: c.vendor,
      name: c.name,
      status: c.status,
    }))
    const fromCatalog = (actionCatalog?.vendors ?? []).map((v) => ({
      vendor: v.vendor,
      name: v.displayName || v.vendor,
      status: "catalog" as const,
    }))
    const map = new Map<string, { vendor: string; name: string; status: string }>()
    for (const row of [...fromLive, ...fromCatalog]) {
      if (!map.has(row.vendor)) map.set(row.vendor, row)
    }
    return Array.from(map.values()).sort((a, b) => a.name.localeCompare(b.name))
  })()

  const HeaderRoot = inline ? InspectorHeader : SheetHeader
  const HeaderTitle = inline ? InspectorTitle : SheetTitle
  const HeaderDescription = inline ? InspectorDescription : SheetDescription

  const content = (
      <>
        <HeaderRoot className="pb-4 border-b border-border mb-4">
          <div className="flex items-center gap-3">
            <div className={cn(
              "flex h-9 w-9 shrink-0 items-center justify-center rounded-md border",
              config.color
            )}>
{boundVendor || node.vendor ? (
  <ConnectorIcon vendor={boundVendor || node.vendor} size="sm" showStatusIndicator={false} />
  ) : (
  <Icon className="h-4 w-4" />
  )}
            </div>
            <div className="min-w-0">
              <HeaderTitle className="text-left">{node.name}</HeaderTitle>
              <HeaderDescription className="text-left">
                {config.label}
              </HeaderDescription>
            </div>
          </div>
        </HeaderRoot>

        <div className="space-y-6">
          {lastRunId && node ? (
            <NodeRunDebugPanel runId={lastRunId} nodeId={node.id} nodeName={node.name} />
          ) : null}

          {/* Setup status — what is still required for this node to work */}
          <div
            className={cn(
              "flex items-start gap-2 border-l-2 py-1 pl-3 text-sm",
              readiness.ready ? "border-l-[color:var(--g-brand)]" : "border-l-[color:var(--g-approval)]",
            )}
            role="status"
          >
            {readiness.ready ? (
              <CheckCircle className="h-4 w-4 shrink-0 mt-0.5 text-[color:var(--g-brand-active)]" />
            ) : (
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-[color:var(--warning)]" />
            )}
            <div className="min-w-0">
              <p className="font-medium text-[13px] text-foreground mb-0.5">
                {readiness.ready ? "Setup complete" : "Setup incomplete"}
              </p>
              <p className="text-xs leading-snug text-muted-foreground">{readiness.summary}</p>
            </div>
          </div>

          {/* Node Type Badge */}
          <div className="flex items-center gap-2 border-y border-[color:var(--g-border-subtle)] py-2.5">
            <Icon className="h-4 w-4 text-muted-foreground" />
            <span className="text-sm font-medium">{config.label}</span>
            {boundVendor && (
              <>
                <span className="text-muted-foreground/50">|</span>
                <span className="text-sm text-muted-foreground">{plainLabel(boundVendor)}</span>
                <div className="ml-auto flex items-center gap-1.5 text-xs font-medium capitalize text-[color:var(--g-text-secondary)]">
                  <div className={cn(
                    "h-1.5 w-1.5 rounded-full",
                    connectorStatus === "connected" ? "bg-[color:var(--g-brand)]" : "bg-[color:var(--g-approval)]"
                  )} />
                  {plainLabel(connectorStatus)}
                </div>
              </>
            )}
          </div>

          {/* G1: Compiled step preview — show that a connector node runs as an
              executable invoke_tool step (never a silent noop) and surface the
              canonical action key + readiness. */}
          {node.type === "connector" && (
            <div className="space-y-2 p-3 rounded-lg border border-border bg-secondary/40">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <Zap className="h-3.5 w-3.5 text-[color:var(--info)]" />
                  <span className="text-xs font-medium text-foreground">Action</span>
                </div>
                {connectorBind.action && (
                  selectedCatalogAction?.implemented || isActionImplemented(boundVendor, boundActionId) ? (
                    <span className="flex items-center gap-1 text-[10px] text-success">
                      <CheckCircle className="h-3 w-3" /> Ready
                    </span>
                  ) : (
                    <span className="flex items-center gap-1 text-[10px] text-warning">
                      <AlertTriangle className="h-3 w-3" /> Check action
                    </span>
                  )
                )}
              </div>
              {connectorBind.action ? (
                <p className="break-words text-xs text-muted-foreground">
                  {selectedCatalogAction?.name ?? plainLabel(boundActionId ?? connectorBind.action, "Selected action")}
                </p>
              ) : (
                <p className="text-[11px] text-muted-foreground">
                  Choose an app and an action below.
                </p>
              )}
              {boundVendor && connectorStatus !== "connected" && (
                <div className="flex items-start gap-1.5 mt-1 p-2 rounded bg-warning/10 border border-warning/20">
                  <AlertTriangle className="h-3.5 w-3.5 text-warning shrink-0 mt-0.5" />
                  <p className="text-[11px] text-warning">
                    {plainLabel(boundVendor)} isn&apos;t connected.{" "}
                    <Link href={`/connectors?type=${encodeURIComponent(boundVendor)}`} className="underline underline-offset-2">
                      Connect it
                    </Link>{" "}
                    so this step can run.
                  </p>
                </div>
              )}
            </div>
          )}

          {/* Basic Info */}
          <div className="space-y-4">
            <div>
              <FieldLabel required>Name</FieldLabel>
              <Input
                value={node.name}
                onChange={(e) => onUpdate({ name: e.target.value })}
                className="h-9 text-sm bg-secondary border-border"
              />
            </div>

            <div>
              <FieldLabel>Description</FieldLabel>
              <textarea
                value={node.description || ""}
                onChange={(e) => onUpdate({ description: e.target.value })}
                className="w-full h-20 rounded-md border border-border bg-secondary px-3 py-2 text-sm resize-none focus:outline-none focus:ring-1 focus:ring-ring"
                placeholder="Describe what this step does..."
              />
            </div>

            <div>
              <FieldLabel>Connection label</FieldLabel>
              <Input
                value={node.dataLabel || ""}
                onChange={(e) => onUpdate({ dataLabel: e.target.value })}
                className="h-9 text-sm bg-secondary border-border"
                placeholder="For example, Approved leads"
              />
              <p className="text-[10px] text-muted-foreground mt-1">
                Optional. Shown on the arrow. It doesn&apos;t change the path.
              </p>
            </div>
          </div>

          {/* Connector bind: vendor + action (always visible for connector nodes) */}
          {node.type === "connector" && (
            <div className="space-y-4 pt-4 border-t border-border">
              <div>
                <h4 className="text-sm font-medium text-foreground">App and action</h4>
                <p className="text-[10px] text-muted-foreground mt-0.5">
                  Apps that aren&apos;t connected are marked.
                </p>
              </div>

              <div>
                <FieldLabel required>App</FieldLabel>
                <select
                  value={boundVendor || ""}
                  onChange={(e) => {
                    const vendor = e.target.value
                    const cleared = { ...node.config }
                    delete cleared.action
                    delete cleared.tool_action
                    delete cleared.selectedAction
                    delete cleared.selected_action
                    onUpdate({
                      vendor: vendor || undefined,
                      selectedAction: undefined,
                      config: connectorConfigWithBind(cleared, {
                        vendor: vendor || undefined,
                        selectedAction: undefined,
                        action: undefined,
                      }),
                      name: vendor
                        ? `${vendor.charAt(0).toUpperCase()}${vendor.slice(1)} connector`
                        : node.name,
                    })
                  }}
                  className="w-full h-9 rounded-md border border-border bg-secondary px-3 text-sm focus:outline-none focus:ring-1 focus:ring-ring"
                >
                  <option value="">Select connector…</option>
                  {vendorOptions.map((opt) => {
                    const live = orgConnectors.find((c) => c.vendor === opt.vendor)
                    const statusLabel = live
                      ? live.status === "active"
                        ? "active"
                        : live.status
                      : opt.status === "connected"
                        ? "active"
                        : opt.status === "catalog"
                          ? "not connected"
                          : opt.status
                    return (
                      <option key={opt.vendor} value={opt.vendor}>
                        {opt.name} ({plainLabel(statusLabel).toLowerCase()})
                      </option>
                    )
                  })}
                </select>
                {orgConnectors.length === 0 && (
                  <p className="text-[10px] text-muted-foreground mt-1">
                    No apps connected yet.{" "}
                    <Link href="/connectors" className="text-info underline-offset-2 hover:underline">
                      Open connectors
                    </Link>{" "}
                    to add one.
                  </p>
                )}
              </div>

              <div>
                <FieldLabel required>Action</FieldLabel>
                <select
                  value={boundActionId || ""}
                  disabled={!boundVendor}
                  onChange={(e) => {
                    const selectedAction = e.target.value
                    const action = compiledConnectorAction(boundVendor, selectedAction)
                    const catalogHit = availableCatalogActions.find(
                      (a) => a.id === selectedAction || a.tool === action,
                    )
                    onUpdate({
                      vendor: boundVendor,
                      selectedAction,
                      name: catalogHit?.name
                        ? `${boundVendor}: ${catalogHit.name}`
                        : node.name,
                      config: connectorConfigWithBind(node.config, {
                        vendor: boundVendor,
                        selectedAction,
                        action,
                      }),
                    })
                  }}
                  className="w-full h-9 rounded-md border border-border bg-secondary px-3 text-sm focus:outline-none focus:ring-1 focus:ring-ring disabled:opacity-50"
                >
                  <option value="">{boundVendor ? "Select an action…" : "Choose an app first"}</option>
                  {availableCatalogActions.map((action) => {
                    const value = action.tool.startsWith(`${boundVendor}.`)
                      ? action.tool.slice(boundVendor!.length + 1)
                      : action.id
                    return (
                      <option key={action.tool || action.id} value={value}>
                        {action.name}
                        {action.kind ? ` · ${plainLabel(action.kind).toLowerCase()}` : ""}
                        {action.implemented === false ? " (not available yet)" : ""}
                      </option>
                    )
                  })}
                </select>
                {selectedCatalogAction?.description && (
                  <p className="text-[10px] text-muted-foreground mt-1">
                    {selectedCatalogAction.description}
                  </p>
                )}
                {connectorBind.action === "apollo.lists.create" && (
                  <p className="text-[11px] text-foreground mt-2 p-2 rounded-md bg-secondary/50 border border-border">
                    Creates an empty list in Apollo. Add another step to put people on it.
                  </p>
                )}
              </div>

              {/* Dynamic Form Fields (legacy mock vendors) */}
              {selectedAction && (
                <div className="space-y-4 p-4 rounded-lg bg-muted/30 border border-border">
                  <div className="flex items-center gap-2 mb-2">
                    <Workflow className="h-4 w-4 text-[color:var(--info)]" />
                    <span className="text-sm font-medium">Action details</span>
                  </div>
                  {selectedAction.fields.map((field) => (
                    <DynamicFormField
                      key={field.name}
                      field={field}
                      value={formValues[field.name] || ""}
                      onChange={(value) => setFormValues(prev => ({ ...prev, [field.name]: value }))}
                    />
                  ))}
                </div>
              )}

              {selectedCatalogAction && !selectedAction && (
                <div className="flex items-center gap-4 p-3 rounded-lg bg-muted/20 border border-border text-xs text-muted-foreground">
                  <div className="flex items-center gap-1.5">
                    <Activity className="h-3.5 w-3.5" />
                    <span>{plainLabel(selectedCatalogAction.kind)}</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Link2 className="h-3.5 w-3.5" />
                    <span className="font-mono">{selectedCatalogAction.tool}</span>
                  </div>
                  {connectorStatus === "connected" && (
                    <div className="flex items-center gap-1.5 text-success">
                      <CircleDot className="h-3.5 w-3.5" />
                      <span>Connected</span>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Type-specific config */}
          {node.type === "agent" && (
            <div className="space-y-4 pt-4 border-t border-border">
              <h4 className="text-sm font-medium text-foreground">Agent settings</h4>
              <div>
                <FieldLabel required>Existing agent</FieldLabel>
                {orgAgents.length === 0 ? (
                  <p className="text-xs text-muted-foreground">
                    No agents yet.{" "}
                    <Link href="/agents" className="text-info underline-offset-2 hover:underline">
                      Open AI Team
                    </Link>{" "}
                    to add one.
                  </p>
                ) : (
                  <select
                    value={String(node.config.agent_id || node.config.agentId || "")}
                    onChange={(e) => {
                      const selected = orgAgents.find((a) => a.id === e.target.value)
                      if (!selected) {
                        onUpdate({
                          config: {
                            ...node.config,
                            agent_id: undefined,
                            agentId: undefined,
                          },
                        })
                        return
                      }
                      onUpdate({
                        name: selected.name,
                        description:
                          selected.description ||
                          [selected.role, selected.department].filter(Boolean).join(" · "),
                        config: {
                          ...node.config,
                          ...agentNodeConfig(selected),
                          task:
                            String(node.config.task || "").trim() ||
                            selected.description ||
                            `Run as ${selected.name}`,
                        },
                      })
                    }}
                    className="w-full h-9 rounded-md border border-border bg-secondary px-3 text-sm focus:outline-none focus:ring-1 focus:ring-ring"
                  >
                    <option value="">Select a trained org agent…</option>
                    {orgAgents.map((agent) => (
                      <option key={agent.id} value={agent.id}>
                        {agentDisplayName(agent.name)}
                        {agent.role ? ` · ${agent.role}` : ""}
                        {agent.department ? ` · ${agent.department}` : ""}
                      </option>
                    ))}
                  </select>
                )}
                <p className="text-[10px] text-muted-foreground mt-1">
                  The agent that does this step.
                </p>
              </div>
              <div>
                <FieldLabel required>Task / assignment</FieldLabel>
                <textarea
                  value={String(node.config.task || node.description || "")}
                  onChange={(e) =>
                    onUpdate({
                      description: e.target.value,
                      config: { ...node.config, task: e.target.value },
                    })
                  }
                  className="w-full h-24 rounded-md border border-border bg-secondary px-3 py-2 text-sm resize-none focus:outline-none focus:ring-1 focus:ring-ring"
                  placeholder="What should this agent do in this step?"
                />
              </div>
              <div>
                <FieldLabel>Model</FieldLabel>
                <ModelSelector
                  value={String(node.config.model || "auto")}
                  onChange={(model) => onUpdate({ config: { ...node.config, model } })}
                  inheritedFrom="agent"
                  onResetToDefault={() => onUpdate({ config: { ...node.config, model: "auto" } })}
                  size="sm"
                />
                <div className="mt-2">
                  <ModelInheritanceChain
                    workspaceModel="auto"
                    agentModel="balanced"
                    taskModel={String(node.config.model || "")}
                  />
                </div>
              </div>
            </div>
          )}

          {node.type === "task" && (
            <div className="space-y-4 pt-4 border-t border-border">
              <h4 className="text-sm font-medium text-foreground">Task settings</h4>
              <div>
                <FieldLabel required>Instructions</FieldLabel>
                <textarea
                  className="w-full h-32 rounded-md border border-border bg-secondary px-3 py-2 text-sm resize-none focus:outline-none focus:ring-1 focus:ring-ring font-mono"
                  placeholder="Enter task instructions for the agent..."
                  value={String(node.config.instruction || node.config.instructions || "")}
                  onChange={(e) =>
                    onUpdate({
                      config: {
                        ...node.config,
                        instruction: e.target.value,
                        instructions: e.target.value,
                      },
                    })
                  }
                />
                <p className="text-[10px] text-muted-foreground mt-1">
                  What this step should do.
                </p>
              </div>
              <div>
                <FieldLabel>Model override</FieldLabel>
                <p className="text-[10px] text-muted-foreground mb-1.5">
                  Uses the agent&apos;s model unless you choose another.
                </p>
                <ModelSelector
                  value={String(node.config.model || "auto")}
                  onChange={(model) => onUpdate({ config: { ...node.config, model } })}
                  inheritedFrom="agent"
                  onResetToDefault={() => onUpdate({ config: { ...node.config, model: "auto" } })}
                  size="sm"
                />
              </div>
            </div>
          )}

{node.type === "approval" && (
  <div className="space-y-2 pt-4 border-t border-border">
    <h4 className="text-sm font-medium text-foreground">Approval</h4>
    <p className="text-sm text-muted-foreground">
      The run waits here until someone approves. Your approval policies decide who that can be.
    </p>
  </div>
)}

  {(node.type === "if" || node.type === "switch") && (
    <BranchRoutingPanel node={node} allNodes={allNodes} onUpdate={onUpdate} />
  )}

  {/* Decision Node Configuration */}
  {node.type === "decision" && (
  <div className="space-y-5 pt-4 border-t border-[color:var(--g-signal)]/20">
    {/* Header */}
    <div className="flex items-center gap-2">
      <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[color:var(--g-signal-surface)]">
        <GitBranch className="h-4 w-4 text-[color:var(--g-signal)]" />
      </div>
      <div>
        <h4 className="text-sm font-medium text-foreground">Decision settings</h4>
        <p className="text-[10px] text-muted-foreground">Choose where the workflow goes next</p>
      </div>
    </div>

    <div className="rounded-lg border border-border bg-secondary/30">
      <button
        type="button"
        onClick={() => setShowDecisionHelp((v) => !v)}
        className="w-full flex items-center justify-between gap-2 px-3 py-2 text-left"
      >
        <span className="text-xs font-medium text-foreground flex items-center gap-1.5">
          <Lightbulb className="h-3.5 w-3.5 text-warning" />
          How to set this up
        </span>
        {showDecisionHelp ? (
          <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />
        )}
      </button>
      {showDecisionHelp && (
        <ol className="px-3 pb-3 space-y-1.5 text-[11px] text-muted-foreground list-decimal list-inside">
          <li>Choose rules, AI, or both.</li>
          <li>Name each branch after a result, such as High risk.</li>
          <li>
            Draw an arrow from each branch to the next step.
            {pathConditionsVisible
              ? " Fill “When to take this branch” for rules."
              : " Leave the conditions empty. AI chooses by branch name."}
          </li>
        </ol>
      )}
    </div>

    {/* Decision Objective */}
    <div>
      <FieldLabel required={decisionStrategy !== "rule-based"}>Decision objective</FieldLabel>
      <Textarea
        value={node.decisionConfig?.objective || ""}
        onChange={(e) => onUpdate({ 
          decisionConfig: { ...node.decisionConfig, objective: e.target.value } 
        })}
        placeholder="What should be decided? e.g., 'Determine if lead is high value'"
        className="h-20 text-sm bg-secondary border-border resize-none"
      />
    </div>

    {/* Decision Strategy */}
    <div>
      <FieldLabel required>Decision strategy</FieldLabel>
      <div className="grid grid-cols-3 gap-2">
        {(["rule-based", "ai-assisted", "hybrid"] as const).map((strategy) => (
          <button
            key={strategy}
            type="button"
            onClick={() => onUpdate({ 
              decisionConfig: { ...node.decisionConfig, strategy } 
            })}
            className={cn(
              "p-2.5 rounded-lg border text-center transition-all",
              decisionStrategy === strategy
                ? "border-[color:var(--g-signal)] bg-[color:var(--g-signal-surface)] text-[color:var(--g-signal)]"
                : "border-border bg-secondary/50 text-muted-foreground hover:border-muted-foreground"
            )}
          >
            <div className="text-xs font-medium capitalize">{strategy.replace("-", " ")}</div>
            <div className="text-[9px] mt-0.5 opacity-70">
              {strategy === "rule-based" && "If/else logic"}
              {strategy === "ai-assisted" && "LLM reasoning"}
              {strategy === "hybrid" && "Rules + AI"}
            </div>
          </button>
        ))}
      </div>
    </div>

    {/* Input Data Sources */}
    <div>
      <FieldLabel>Input data sources</FieldLabel>
      <p className="text-[10px] text-muted-foreground mb-1.5">
        Notes only. These don&apos;t bring in live data yet.
      </p>
      <div className="space-y-1.5">
        {["Previous node outputs", "CRM data", "Engagement metrics", "Enriched data"].map((source) => (
          <label key={source} className="flex items-center gap-2 p-2 rounded-md bg-secondary/30 hover:bg-secondary/50 cursor-pointer">
            <input
              type="checkbox"
              checked={node.decisionConfig?.inputSources?.includes(source) || false}
              onChange={(e) => {
                const current = node.decisionConfig?.inputSources || []
                const updated = e.target.checked 
                  ? [...current, source]
                  : current.filter(s => s !== source)
                onUpdate({ decisionConfig: { ...node.decisionConfig, inputSources: updated } })
              }}
              className="rounded border-border"
            />
            <span className="text-sm text-foreground">{source}</span>
          </label>
        ))}
      </div>
    </div>

    {/* Conditions (for rule-based) */}
    {decisionStrategy === "rule-based" && (
      <div>
        <FieldLabel required>Conditions</FieldLabel>
        <Textarea
          value={node.decisionConfig?.conditions || ""}
          onChange={(e) => onUpdate({ 
            decisionConfig: { ...node.decisionConfig, conditions: e.target.value } 
          })}
          placeholder="If score > 80 → High Value&#10;If score 40-80 → Medium Value&#10;Else → Low Value"
          className="h-24 text-sm bg-secondary border-border resize-none font-mono"
        />
        <p className="text-[10px] text-muted-foreground mt-1">
          Notes for your team. Each branch&apos;s “When to take this branch” is what the run checks, top to bottom.
        </p>
      </div>
    )}

    {/* AI Instructions (for ai-assisted/hybrid) */}
    {(decisionStrategy === "ai-assisted" || decisionStrategy === "hybrid") && (
      <div>
        <FieldLabel required>AI Instructions</FieldLabel>
        <Textarea
          value={node.decisionConfig?.conditions || ""}
          onChange={(e) => onUpdate({ 
            decisionConfig: { ...node.decisionConfig, conditions: e.target.value } 
          })}
          placeholder="Choose the best next action based on customer intent, engagement history, and available data signals..."
          className="h-24 text-sm bg-secondary border-border resize-none"
        />
        <p className="text-[10px] text-muted-foreground mt-1">
          How AI should choose between the branches below.
        </p>
      </div>
    )}

    {/* Output Paths */}
    <div>
      <div className="flex items-center justify-between mb-1.5">
        <FieldLabel required>Output branches</FieldLabel>
        <button
          type="button"
          onClick={() => {
            const paths = node.outputPaths || []
            const newPath: DecisionPath = {
              id: `path-${Date.now()}`,
              label: `Path ${paths.length + 1}`,
            }
            onUpdate({ outputPaths: [...paths, newPath] })
          }}
          className="flex items-center gap-1 text-[10px] text-[color:var(--g-signal)] hover:text-[color:var(--g-signal)]"
        >
          <Plus className="h-3 w-3" />
          Add path
        </button>
      </div>
      <p className="text-[10px] text-muted-foreground mb-2">
        Connect each branch to a different step.
        {!pathConditionsVisible &&
          " AI chooses a branch by name."}
      </p>
      {pathConditionsVisible && (
        <div className="grid grid-cols-[1fr_1fr_auto] gap-2 px-2 mb-1">
          <span className="text-xs text-muted-foreground">Branch name</span>
          <span className="text-xs text-muted-foreground">When to take this branch</span>
          <span />
        </div>
      )}
      <div className="space-y-2">
        {(node.outputPaths || []).map((path, idx) => (
          <div key={path.id} className="flex items-center gap-2 p-2 rounded-lg bg-secondary/30 border border-border">
            <div className={cn(
              "h-2 w-2 rounded-full shrink-0",
              idx === 0 && "bg-chart-1",
              idx === 1 && "bg-chart-2",
              idx === 2 && "bg-chart-3",
              idx >= 3 && "bg-muted-foreground"
            )} />
            <Input
              value={path.label}
              onChange={(e) => {
                const updated = [...(node.outputPaths || [])]
                updated[idx] = { ...path, label: e.target.value }
                onUpdate({ outputPaths: updated })
              }}
              className="h-7 text-xs bg-secondary border-border flex-1"
              placeholder="Branch name (e.g. High risk)"
              aria-label="Branch name"
            />
            {pathConditionsVisible && (
              <Input
                value={path.condition || ""}
                onChange={(e) => {
                  const updated = [...(node.outputPaths || [])]
                  updated[idx] = { ...path, condition: e.target.value }
                  onUpdate({ outputPaths: updated })
                }}
                className="h-7 text-xs bg-secondary border-border flex-1 font-mono"
                placeholder={path.isDefault ? "Default fallback" : "e.g. score > 80"}
                aria-label="When to take this branch"
              />
            )}
            {path.isDefault && (
              <span className="text-[9px] text-muted-foreground px-1.5 py-0.5 bg-muted rounded shrink-0">Default</span>
            )}
            <button
              type="button"
              onClick={() => {
                const updated = (node.outputPaths || []).filter(p => p.id !== path.id)
                onUpdate({ outputPaths: updated })
              }}
              aria-label={`Remove branch ${path.label || ""}`.trim()}
              className="p-1 text-muted-foreground hover:text-destructive"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        ))}
      </div>
    </div>

    <BranchTargetsEditor node={node} allNodes={allNodes} onUpdate={onUpdate} />

    {/* AI Reasoning Display (if available) */}
    {node.decisionConfig?.reasoning && (
      <div className="p-3 rounded-lg bg-success/5 border border-success/20">
        <div className="flex items-center gap-2 mb-2">
          <GitBranch className="h-4 w-4 text-success" />
          <span className="text-xs font-medium text-success">Why this path</span>
          <span className="ml-auto text-[10px] text-success bg-success/20 px-1.5 py-0.5 rounded">
            {node.decisionConfig.reasoning.confidence}% confidence
          </span>
        </div>
        <p className="text-xs text-muted-foreground mb-2">
          {node.decisionConfig.reasoning.summary}
        </p>
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">Key factors:</p>
          {node.decisionConfig.reasoning.factors?.map((factor, i) => (
            <div key={i} className="flex items-center gap-1.5 text-xs text-foreground">
              <CheckCircle className="h-3 w-3 text-success" />
              {factor}
            </div>
          ))}
        </div>
        <div className="mt-2 pt-2 border-t border-success/20">
          <span className="text-[10px] text-success">
            Selected: {node.decisionConfig.reasoning.chosenPath}
          </span>
        </div>
      </div>
    )}
  </div>
  )}

  {/* Agent Council Configuration */}
  {node.type === "council" && (
  <div className="space-y-5 pt-4 border-t border-warning/20">
    {/* Header */}
    <div className="flex items-center gap-2">
      <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-warning/20">
        <Users className="h-4 w-4 text-warning" />
      </div>
      <div>
        <h4 className="text-sm font-medium text-foreground">Council settings</h4>
        <p className="text-[10px] text-muted-foreground">Several agents decide together</p>
      </div>
    </div>

    {/* Council Objective */}
    <div>
      <label htmlFor="council-objective" className="text-xs font-medium text-muted-foreground mb-1.5 block">
        Council objective
      </label>
      <Textarea
        id="council-objective"
        value={node.councilConfig?.objective || ""}
        onChange={(e) => onUpdate({
          councilConfig: { ...node.councilConfig, objective: e.target.value }
        })}
        placeholder="What should this group of agents decide? e.g., 'Choose best follow-up strategy for this lead'"
        className="h-20 text-sm bg-secondary border-border resize-none"
      />
    </div>

    {/* Participating Agents — org/pack agents first (STA-321); mock personas as advanced */}
    <div>
      <div className="flex items-center justify-between mb-1.5">
        <label className="text-xs font-medium text-muted-foreground">
          Participating agents
        </label>
        <span className="text-[10px] text-warning">
          {node.councilConfig?.participatingAgents?.length || 0} selected
        </span>
      </div>
      {orgAgents.length > 0 ? (
        <p className="mb-2 text-[11px] text-muted-foreground">
          Filled in from your installed packs.
        </p>
      ) : (
        <p className="mb-2 text-[11px] text-muted-foreground">
          No org agents loaded — empty selection uses org defaults at run time.
        </p>
      )}
      <div className="space-y-2">
        {(orgAgents.length > 0
          ? orgAgents.map((agent) => ({
              id: agent.id,
              name: agent.name,
              role: agent.role || "Contributor",
              style: "analytical" as const,
            }))
          : FALLBACK_COUNCIL_PERSONAS.map((agent) => ({
              id: agent.id,
              name: agent.name,
              role: agent.role,
              style: agent.style,
            }))
        ).map((agent) => {
          const isSelected = node.councilConfig?.participatingAgents?.some(a => a.id === agent.id) || false
          return (
            <label 
              key={agent.id} 
              className={cn(
                "flex items-center gap-3 p-2.5 rounded-lg border cursor-pointer transition-all",
                isSelected 
                  ? "border-warning/50 bg-warning/10" 
                  : "border-border bg-secondary/30 hover:bg-secondary/50"
              )}
            >
              <input
                type="checkbox"
                checked={isSelected}
                onChange={(e) => {
                  const current = node.councilConfig?.participatingAgents || []
                  const updated = e.target.checked
                    ? [...current, { 
                        id: agent.id, 
                        name: agent.name, 
                        role: agent.role, 
                        expertise: agent.role,
                        confidenceStyle: agent.style as "cautious" | "fast" | "analytical" | "creative"
                      }]
                    : current.filter(a => a.id !== agent.id)
                  const agentIds = updated.map((a) => a.id)
                  onUpdate({
                    councilConfig: { ...node.councilConfig, participatingAgents: updated },
                    config: { ...node.config, agentIds, agent_ids: agentIds },
                  })
                }}
                className="rounded border-border"
              />
              <div className="flex-1">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium text-foreground">{agentDisplayName(agent.name)}</span>
                  <Badge variant="outline" className="text-[9px] py-0 h-4">
                    {agent.style}
                  </Badge>
                </div>
                <span className="text-xs text-muted-foreground">{agent.role}</span>
              </div>
            </label>
          )
        })}
      </div>
    </div>

    {/* Debate Mode */}
    <div>
      <label className="text-xs font-medium text-muted-foreground mb-1.5 block">
        Debate mode
      </label>
      <div className="grid grid-cols-2 gap-2">
        {([
          { id: "consensus", label: "Consensus required", desc: "All must agree" },
          { id: "majority", label: "Majority vote", desc: "Most votes wins" },
          { id: "lead-decides", label: "Lead agent decides", desc: "One agent leads" },
          { id: "human-approval", label: "Human approval", desc: "User must confirm" },
        ] as const).map((mode) => (
          <button
            key={mode.id}
            onClick={() => onUpdate({
              councilConfig: { ...node.councilConfig, debateMode: mode.id }
            })}
            className={cn(
              "p-2.5 rounded-lg border text-left transition-all",
              node.councilConfig?.debateMode === mode.id
                ? "border-warning bg-warning/10"
                : "border-border bg-secondary/50 hover:border-muted-foreground"
            )}
          >
            <div className="text-xs font-medium text-foreground">{mode.label}</div>
            <div className="text-[10px] text-muted-foreground">{mode.desc}</div>
          </button>
        ))}
      </div>
    </div>

    {/* Evidence Sources */}
    <div>
      <label className="text-xs font-medium text-muted-foreground mb-1.5 block">
        Evidence sources
      </label>
      <div className="space-y-1.5">
        {["Previous node outputs", "CRM data", "Billing data", "Support tickets", "Knowledge base", "Documents"].map((source) => (
          <label key={source} className="flex items-center gap-2 p-2 rounded-md bg-secondary/30 hover:bg-secondary/50 cursor-pointer">
            <input
              type="checkbox"
              checked={node.councilConfig?.evidenceSources?.includes(source) || false}
              onChange={(e) => {
                const current = node.councilConfig?.evidenceSources || []
                const updated = e.target.checked
                  ? [...current, source]
                  : current.filter(s => s !== source)
                onUpdate({ councilConfig: { ...node.councilConfig, evidenceSources: updated } })
              }}
              className="rounded border-border"
            />
            <span className="text-sm text-foreground">{source}</span>
          </label>
        ))}
      </div>
    </div>

    {/* Output Options */}
    <div>
      <div className="flex items-center justify-between mb-1.5">
        <label className="text-xs font-medium text-muted-foreground">
          Output options
        </label>
        <button
          onClick={() => {
            const options = node.councilConfig?.outputOptions || []
            const newOption = {
              id: `option-${Date.now()}`,
              label: `Option ${options.length + 1}`,
            }
            onUpdate({ councilConfig: { ...node.councilConfig, outputOptions: [...options, newOption] } })
          }}
          className="flex items-center gap-1 text-[10px] text-warning hover:text-warning"
        >
          <Plus className="h-3 w-3" />
          Add option
        </button>
      </div>
      <div className="space-y-2">
        {(node.councilConfig?.outputOptions || []).map((option, idx) => (
          <div key={option.id} className="flex items-center gap-2 p-2 rounded-lg bg-secondary/30 border border-border">
            <div className={cn(
              "h-2 w-2 rounded-full",
              idx === 0 && "bg-success",
              idx === 1 && "bg-destructive",
              idx === 2 && "bg-warning",
              idx >= 3 && "bg-muted-foreground"
            )} />
            <Input
              value={option.label}
              onChange={(e) => {
                const updated = [...(node.councilConfig?.outputOptions || [])]
                updated[idx] = { ...option, label: e.target.value }
                onUpdate({ councilConfig: { ...node.councilConfig, outputOptions: updated } })
              }}
              className="h-7 text-xs bg-secondary border-border flex-1"
              placeholder="Option label"
            />
            <button
              onClick={() => {
                const updated = (node.councilConfig?.outputOptions || []).filter(o => o.id !== option.id)
                onUpdate({ councilConfig: { ...node.councilConfig, outputOptions: updated } })
              }}
              aria-label={`Remove option ${option.label || ""}`.trim()}
              className="p-1 text-muted-foreground hover:text-destructive"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        ))}
      </div>
    </div>

    {/* Final Decision Display (if available) */}
    {node.councilConfig?.finalDecision && (
      <div className="p-3 rounded-lg bg-success/5 border border-success/20">
        <div className="flex items-center gap-2 mb-2">
          <CheckCircle className="h-4 w-4 text-success" />
          <span className="text-xs font-medium text-success">Council decision</span>
          <span className="ml-auto text-[10px] text-success bg-success/20 px-1.5 py-0.5 rounded">
            {node.councilConfig.finalDecision.confidence}% confidence
          </span>
        </div>
        <div className="text-sm font-medium text-foreground mb-1">
          {node.councilConfig.finalDecision.recommendation}
        </div>
        <p className="text-xs text-muted-foreground mb-2">
          Method: {plainLabel(node.councilConfig.finalDecision.method?.replaceAll("-", "_"))}
        </p>
        {node.councilConfig.finalDecision.keyReasons && (
          <div className="space-y-1">
            <p className="text-xs text-muted-foreground">Key reasons:</p>
            {node.councilConfig.finalDecision.keyReasons.map((reason, i) => (
              <div key={i} className="flex items-center gap-1.5 text-xs text-foreground">
                <CheckCircle className="h-3 w-3 text-success" />
                {reason}
              </div>
            ))}
          </div>
        )}
        {node.councilConfig.finalDecision.dissentingOpinions && node.councilConfig.finalDecision.dissentingOpinions.length > 0 && (
          <div className="mt-2 pt-2 border-t border-warning/20">
            <p className="text-xs text-warning mb-1">Dissenting opinions:</p>
            {node.councilConfig.finalDecision.dissentingOpinions.map((dissent, i) => (
              <div key={i} className="text-xs text-muted-foreground">
                {dissent.opinion}
              </div>
            ))}
          </div>
        )}
      </div>
    )}
  </div>
  )}
  
        </div>

        {/* Footer actions */}
        <div className="mt-6 pt-4 border-t border-border flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            className="h-9 gap-1.5 flex-1"
            type="button"
            onClick={() => onDuplicate?.()}
            disabled={!onDuplicate}
          >
            <Copy className="h-3.5 w-3.5" />
            Duplicate
          </Button>
          <Button
            variant="outline"
            size="sm"
            className="h-9 gap-1.5 text-destructive hover:text-destructive flex-1"
            type="button"
            onClick={() => onDelete?.()}
            disabled={!onDelete}
          >
            <Trash2 className="h-3.5 w-3.5" />
            Delete
          </Button>
        </div>
      </>
  )

  if (inline) {
    return <div className="px-4 py-4">{content}</div>
  }

  return (
    <Sheet open={!!node} onOpenChange={() => onClose()}>
      <SheetContent className="w-full max-w-full sm:w-[540px] sm:max-w-[540px] overflow-y-auto px-6">
        {content}
      </SheetContent>
    </Sheet>
  )
}

function InspectorHeader({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={className}>{children}</div>
}

function InspectorTitle({ className, children }: { className?: string; children: ReactNode }) {
  return <h2 className={cn("text-[15px] font-semibold leading-6 text-foreground truncate", className)}>{children}</h2>
}

function InspectorDescription({ className, children }: { className?: string; children: ReactNode }) {
  return <p className={cn("text-xs text-muted-foreground", className)}>{children}</p>
}

export default function WorkflowBuilderPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params)
  const router = useRouter()
  const searchParams = useSearchParams()
  const suggestionIdParam = searchParams?.get("suggestionId")?.trim() || null
  const [showSuggestionEvidence, setShowSuggestionEvidence] = useState(Boolean(suggestionIdParam))
  
  // Persistence state
  const canPersist = isPersistableWorkflowId(id)
  const { data: workflowListData } = useSWR(
    canPersist ? "workflow-builder-recent" : null,
    () => workflowsApi.list(),
    { revalidateOnFocus: false },
  )
  const { data: orgAgentsData } = useSWR(
    "workflow-builder-org-agents",
    () => agentsApi.list(),
    { revalidateOnFocus: false },
  )
  const { data: orgConnectorsData } = useSWR(
    "workflow-builder-org-connectors",
    () => connectorsApi.list(),
    { revalidateOnFocus: false },
  )
  const { data: actionCatalogData } = useSWR(
    "workflow-builder-action-catalog",
    () => connectorsApi.actionCatalog(),
    { revalidateOnFocus: false },
  )
  const { data: orgInstallsData } = useSWR(
    "workflow-builder-org-installs",
    () => marketplaceApi.listInstalls({ status: "active", limit: 100 }),
    { revalidateOnFocus: false },
  )
  // Control tier only: a lower plan isn't asked for the panel (no 403, no console error).
  const { data: nodeReliabilityData } = useNodeReliability(id, canPersist)
  const reliabilityByLabel = useMemo(() => {
    const map = new Map<string, string>()
    for (const row of nodeReliabilityData?.nodes ?? []) {
      const label = (row.label || row.nodeKey || "").toLowerCase()
      if (label && row.message) map.set(label, row.message)
    }
    return map
  }, [nodeReliabilityData?.nodes])
  const orgAgents = useMemo((): BuilderOrgAgent[] => {
    return (orgAgentsData?.agents ?? []).map((agent) => ({
      id: agent.id,
      name: agentDisplayName(agent.name),
      role: agent.role || undefined,
      department: agent.department || undefined,
      description: agent.description || undefined,
      status: agent.status || undefined,
      capabilities: agent.capabilities,
      lastAction: agent.lastAction || undefined,
      config: (agent as { config?: Record<string, unknown> | null }).config ?? null,
    }))
  }, [orgAgentsData?.agents])
  const orgConnectors = useMemo(
    () => orgConnectorsData?.connectors ?? [],
    [orgConnectorsData?.connectors],
  )
  const [agentDepartmentFilter, setAgentDepartmentFilter] = useState<string>("all")
  const [agentRoleFilter, setAgentRoleFilter] = useState<string>("all")
  const agentDepartments = useMemo(() => listAgentDepartments(orgAgents), [orgAgents])
  const agentRoles = useMemo(() => listAgentRoles(orgAgents), [orgAgents])
  const installedAgentIds = useMemo(
    () => collectInstalledAgentIds(orgInstallsData?.installs ?? []),
    [orgInstallsData?.installs],
  )
  const recentWorkflows = useMemo(() => {
    const rows = workflowListData?.workflows ?? []
    return rows
      .filter((workflow) => workflow.id && workflow.id !== id)
      .slice(0, 5)
  }, [workflowListData, id])
  const [inspectorMode, setInspectorMode] = useState<InspectorMode>("configure")
  // The inspector stays closed until something on the canvas is selected or a tool opens it.
  const [inspectorOpen, setInspectorOpen] = useState(false)
  const [mesonAttention, setMesonAttention] = useState(false)
  const mesonPanelOpen = inspectorOpen && inspectorMode === "meson"
  const isNarrowViewport = useIsMobile(1024)
  const prevNodeCountRef = useRef(0)
  const [intelligenceOpen, setIntelligenceOpen] = useState(false)
  const [intelligenceInitialTab, setIntelligenceInitialTab] = useState<"simulate" | "risk" | "dryrun">("simulate")
  const [prefetchedDryRun, setPrefetchedDryRun] = useState<WorkflowDryRunResponse | null>(null)
  const [intelligenceSession, setIntelligenceSession] = useState(0)
  const [isLoadingGraph, setIsLoadingGraph] = useState(canPersist)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [workflowMeta, setWorkflowMeta] = useState<WorkflowMeta>(defaultWorkflowMeta)
  const workflowPurpose = (workflowMeta.description || "").trim()
  const [lastSavedAt, setLastSavedAt] = useState<Date | null>(null)
  const [lastRunId, setLastRunId] = useState<string | null>(null)
  
  const seedOverride = useBuilderSeed()
  const [nodes, setNodes] = useState<WorkflowNode[]>(() => seedOverride ?? [])
  const nodesRef = useRef(nodes)
  useEffect(() => {
    nodesRef.current = nodes
  }, [nodes])
  const newStepPosition = useCallback(() => nextStepPosition(nodesRef.current.map(stepBox)), [])
  // Keep IF / Switch / Decision branch targets in step with their connections, so a
  // newly drawn edge is routed to a free branch and a removed edge frees its branch.
  useEffect(() => {
    setNodes((prev) => {
      let changed = false
      const next = prev.map((n) => {
        const reconciled = reconcileBranchTargets(n)
        if (reconciled !== n) changed = true
        return reconciled
      })
      return changed ? next : prev
    })
  }, [nodes])
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [traceOverlay, setTraceOverlay] = useState(false)
  const [activeLibrary, setActiveLibrary] = useState<"agents" | "connectors" | "sources" | "tools" | "decisions">("agents")
  const [searchQuery, setSearchQuery] = useState("")
  const filteredOrgAgents = useMemo(
    () =>
      filterBuilderAgents(orgAgents, {
        query: searchQuery,
        department: agentDepartmentFilter === "all" ? "" : agentDepartmentFilter,
        role: agentRoleFilter === "all" ? "" : agentRoleFilter,
      }),
    [orgAgents, searchQuery, agentDepartmentFilter, agentRoleFilter],
  )
  const { data: registeredSourcesData } = useSWR("/api/sources", () => sourcesApi.list())
  const registeredSources = registeredSourcesData?.sources ?? []
  const [libraryPanelOpen, setLibraryPanelOpen] = useState(false)
  const libraryPanelTimerRef = useRef<NodeJS.Timeout | null>(null)
  
  // Dialog state for connect/disconnect confirmation
  const [dialogOpen, setDialogOpen] = useState(false)
  const [dialogType, setDialogType] = useState<"connect" | "disconnect">("connect")
  const [pendingConnection, setPendingConnection] = useState<{ from: string; to: string } | null>(null)
  // Clicking an edge only selects it; removal is a deliberate second step (X button or Delete key).
  const [selectedEdge, setSelectedEdge] = useState<{ from: string; to: string } | null>(null)

  useEffect(() => {
    if (!selectedEdge) return
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null
      if (target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return
      if (e.key === "Escape") {
        setSelectedEdge(null)
      } else if (e.key === "Delete" || e.key === "Backspace") {
        e.preventDefault()
        const { from, to } = selectedEdge
        setNodes((prev) =>
          prev.map((n) => (n.id === from ? { ...n, connections: n.connections.filter((c) => c !== to) } : n)),
        )
        setSelectedEdge(null)
        toast.info("Connection removed")
      }
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [selectedEdge])
  
  // Drag-to-connect state
  const [isDraggingConnection, setIsDraggingConnection] = useState(false)
  const [dragSourceNodeId, setDragSourceNodeId] = useState<string | null>(null)
  const [dragMousePosition, setDragMousePosition] = useState<{ x: number; y: number } | null>(null)
  const canvasRef = useRef<HTMLDivElement>(null)
  
  // Settings dialog state
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [scheduleEditorOpen, setScheduleEditorOpen] = useState(false)
  const [settingsName, setSettingsName] = useState("")
  const [settingsDescription, setSettingsDescription] = useState("")
  
  // Debate view dialog state
  const [debateDialogOpen, setDebateDialogOpen] = useState(false)
  const [debateNodeId, setDebateNodeId] = useState<string | null>(null)
  const debateNode = nodes.find(n => n.id === debateNodeId) || null
  
  // Saving and running state
  const persistenceLock = useRef(false)
  const [isSaving, setIsSaving] = useState(false)
  const [isRunning, setIsRunning] = useState(false)
  // G1: live blocking-issue count to disable Save/Publish + drive warnings.
  const connectorBlockingIssues = useMemo(
    () =>
      getConnectorValidationIssues(nodes, {
        connectedVendors: connectedVendorSet(orgConnectorsData?.connectors),
        catalogActions: catalogActionIndex(actionCatalogData),
        isLegacyActionImplemented: isActionImplemented,
      }).filter((i) => i.severity === "error"),
    [nodes, orgConnectorsData?.connectors, actionCatalogData],
  )
  // Execution mode state
  const [isExecuting, setIsExecuting] = useState(false)
  const [executionStep, setExecutionStep] = useState(0)
  const [executionStartTime, setExecutionStartTime] = useState<number | null>(null)
  const [executionElapsed, setExecutionElapsed] = useState(0)
  const [executionStatus, setExecutionStatus] = useState<
    "idle" | "running" | "completed" | "error" | "paused" | "cancelled" | "waiting"
  >("idle")
  const [executionError, setExecutionError] = useState<string | null>(null)
  const [isInterrupting, setIsInterrupting] = useState(false)
  
  // Mobile detection for touch-friendly UI
  const [isMobile, setIsMobile] = useState(false)
  const [showMobileNodeList, setShowMobileNodeList] = useState(false)
  
  useEffect(() => {
    const checkMobile = () => {
      setIsMobile(window.innerWidth < 768 || 'ontouchstart' in window)
    }
    checkMobile()
    window.addEventListener('resize', checkMobile)
    return () => window.removeEventListener('resize', checkMobile)
  }, [])
  
  // Load workflow on mount for UUID routes
  useEffect(() => {
    if (!canPersist) {
      startTransition(() => setIsLoadingGraph(false))
      return
    }
    
    async function loadGraph() {
      try {
        setIsLoadingGraph(true)
        setLoadError(null)
        const result = await loadBuilderGraph(id)
        if (result) {
          setWorkflowMeta(result.meta)
          setSettingsName(result.meta.name)
          setSettingsDescription(result.meta.description || "")
          setNodes(result.nodes)
        }
      } catch (err) {
        console.error("[WorkflowBuilder] Failed to load graph:", err)
        setLoadError(err instanceof Error ? err.message : "Failed to load workflow")
      } finally {
        setIsLoadingGraph(false)
      }
    }
    
    loadGraph()
  }, [id, canPersist])

  // Auto-bind Lead Enrichment Coordinator + fill Apollo/Clay/HubSpot instructions once agents load.
  const enrichmentSetupAppliedRef = useRef<string | null>(null)
  useEffect(() => {
    if (enrichmentSetupAppliedRef.current === id) return
    if (isLoadingGraph || orgAgents.length === 0 || nodes.length === 0) return
    const result = applyEnrichmentWorkflowSetup(nodes, orgAgents)
    enrichmentSetupAppliedRef.current = id
    if (!result.changed) return
    setNodes(result.nodes)
    toast.success("Enrichment workflow configured", {
      description: [
        result.agentName ? `Agent: ${result.agentName}` : null,
        result.boundAgents ? `${result.boundAgents} agent step(s) bound` : null,
        result.filledInstructions ? `${result.filledInstructions} instruction(s) filled` : null,
        result.convertedTasks ? `${result.convertedTasks} connector step(s) restored` : null,
      ]
        .filter(Boolean)
        .join(" · "),
    })
  }, [id, isLoadingGraph, orgAgents, nodes])
  
  // G4: deep-link seeding. When the builder is opened from a connector page with
  // ?vendor=&action=, drop a pre-configured connector node onto a fresh canvas so
  // the user lands ready to wire it up. Runs once after any graph load settles.
  const deepLinkAppliedRef = useRef(false)
  useEffect(() => {
    if (deepLinkAppliedRef.current) return
    if (isLoadingGraph) return
    const vendor = searchParams?.get("vendor")?.trim()
    if (!vendor) return
    deepLinkAppliedRef.current = true

    const rawAction = searchParams?.get("action")?.trim() || undefined
    // Action keys arrive as `{vendor}.{actionId}`; strip the vendor prefix for selectedAction.
    const selectedAction = rawAction
      ? rawAction.includes(".")
        ? rawAction.split(".").slice(1).join(".")
        : rawAction
      : undefined
    const vendorLabel = vendor.charAt(0).toUpperCase() + vendor.slice(1)
    const nodeName = selectedAction ? `${vendorLabel}: ${selectedAction}` : vendorLabel

    window.setTimeout(() => {
      setNodes((prev) => [
        ...prev,
        {
          id: nextGeneratedNodeId(),
          type: "connector",
          name: nodeName,
          description: `Added from the ${vendorLabel} connector`,
          config: {},
          position: nextStepPosition(prev.map(stepBox)),
          connections: [],
          state: "idle",
          vendor,
          selectedAction,
        },
      ])
      toast.success(`Added ${vendorLabel} step`, {
        description: selectedAction ? `Action: ${selectedAction}` : "Configure the action to continue",
      })
    }, 0)
  }, [isLoadingGraph, searchParams])

  // Deep-link seeding from Data Sources "Use" — ?sourceId=&sourceName= drops a source node.
  const sourceDeepLinkAppliedRef = useRef(false)
  useEffect(() => {
    if (sourceDeepLinkAppliedRef.current) return
    if (isLoadingGraph) return
    const sourceId = searchParams?.get("sourceId")?.trim()
    if (!sourceId) return
    sourceDeepLinkAppliedRef.current = true

    const sourceName = searchParams?.get("sourceName")?.trim() || "Data Source"
    const sourceType = searchParams?.get("sourceType")?.trim() || "source"

    window.setTimeout(() => {
      setActiveLibrary("sources")
      setLibraryPanelOpen(true)
      setNodes((prev) => [
        ...prev,
        {
          id: nextGeneratedNodeId(),
          type: "source",
          name: sourceName,
          description: `Registered ${sourceType} source`,
          config: { source_id: sourceId, source_type: sourceType },
          position: nextStepPosition(prev.map(stepBox)),
          connections: [],
          state: "idle",
          dataLabel: sourceName.toLowerCase().replace(/\s+/g, "_"),
        },
      ])
      toast.success(`Added ${sourceName}`, {
        description: "Wire downstream agents or tools to extract scoped data",
      })
    }, 0)
  }, [isLoadingGraph, searchParams])

  useEffect(() => {
    if (suggestionIdParam) {
      setShowSuggestionEvidence(true)
    }
  }, [suggestionIdParam])
  
  // Elapsed time timer
  useEffect(() => {
    let interval: NodeJS.Timeout
    if (isExecuting && executionStartTime) {
      interval = setInterval(() => {
        setExecutionElapsed(Math.floor((Date.now() - executionStartTime) / 1000))
      }, 100)
    }
    return () => clearInterval(interval)
  }, [isExecuting, executionStartTime])
  
  const changeInspectorMode = useCallback((mode: InspectorMode) => {
    setInspectorMode(mode)
    setInspectorOpen(true)
    if (mode === "meson") setMesonAttention(false)
  }, [])

  const closeInspector = useCallback(() => {
    setInspectorOpen(false)
    setInspectorMode("configure")
    setSelectedNodeId(null)
    setSelectedEdge(null)
  }, [])

  const toggleMesonPanel = useCallback(() => {
    if (mesonPanelOpen) closeInspector()
    else changeInspectorMode("meson")
  }, [changeInspectorMode, closeInspector, mesonPanelOpen])

  const graphSeededRef = useRef(false)
  useEffect(() => {
    // The saved graph arriving is not the user adding a step; only later additions flag Meson.
    if (!graphSeededRef.current) {
      if (nodes.length > 0 || !isLoadingGraph) graphSeededRef.current = true
      prevNodeCountRef.current = nodes.length
      return
    }
    if (nodes.length > prevNodeCountRef.current && inspectorMode !== "meson") {
      setMesonAttention(true)
    }
    prevNodeCountRef.current = nodes.length
  }, [nodes.length, isLoadingGraph, inspectorMode])

  // Selecting a step opens Configure; clearing the selection closes Configure (other modes stay put).
  const inspectorModeRef = useRef(inspectorMode)
  inspectorModeRef.current = inspectorMode
  useEffect(() => {
    if (selectedNodeId) {
      setInspectorMode("configure")
      setInspectorOpen(true)
    } else if (inspectorModeRef.current === "configure") {
      setInspectorOpen(false)
    }
  }, [selectedNodeId])

  useEffect(() => {
    if (executionStatus === "running") {
      setInspectorMode("trace")
      setInspectorOpen(true)
    }
  }, [executionStatus])

  // Esc closes the inspector when no field or dialog has focus.
  useEffect(() => {
    if (!inspectorOpen) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return
      const target = e.target as HTMLElement | null
      if (target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return
      if (document.querySelector("[role=dialog][data-state=open]")) return
      closeInspector()
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [inspectorOpen, closeInspector])

  // Get selected node object
  const selectedNode = nodes.find((n) => n.id === selectedNodeId) || null

  // Start/End are read from the graph: entry steps have no incoming edge, terminal steps no outgoing one.
  const graphEnds = useMemo(() => {
    const incoming = new Set<string>()
    for (const n of nodes) {
      for (const to of n.connections) incoming.add(to)
      for (const path of n.outputPaths ?? n.decisionConfig?.outputPaths ?? []) {
        if (path.targetNodeId) incoming.add(path.targetNodeId)
      }
    }
    const hasOutgoing = (n: WorkflowNode) =>
      n.connections.length > 0 ||
      (n.outputPaths ?? n.decisionConfig?.outputPaths ?? []).some((p) => Boolean(p.targetNodeId))
    const toEnd = (n: WorkflowNode): GraphEndNode => {
      const cfg = getNodeTypeConfig(n.type)
      return {
        id: n.id,
        name: n.name,
        typeLabel: cfg.label,
        icon: cfg.icon,
        configKeys: Object.keys(n.config ?? {}),
      }
    }
    const entry = nodes.filter((n) => !incoming.has(n.id))
    const terminal = nodes.filter((n) => !hasOutgoing(n))
    return {
      entryIds: new Set(entry.map((n) => n.id)),
      terminalIds: new Set(terminal.map((n) => n.id)),
      entryNodes: entry.map(toEnd),
      terminalNodes: terminal.map(toEnd),
    }
  }, [nodes])

  // Check if two nodes are connected (in either direction)
  const areNodesConnected = useCallback((nodeA: string, nodeB: string) => {
    const nodeAData = nodes.find((n) => n.id === nodeA)
    const nodeBData = nodes.find((n) => n.id === nodeB)
    if (!nodeAData || !nodeBData) return false
    return nodeAData.connections.includes(nodeB) || nodeBData.connections.includes(nodeA)
  }, [nodes])

  // Visual connect state per node while a connection is being dragged.
  const connectStateFor = useCallback((nodeId: string): NodeConnectState => {
    if (!isDraggingConnection || !dragSourceNodeId) return "idle"
    if (nodeId === dragSourceNodeId) return "source"
    return areNodesConnected(dragSourceNodeId, nodeId) ? "invalid" : "valid"
  }, [isDraggingConnection, dragSourceNodeId, areNodesConnected])

  // Rendered node footprints so edges meet the real handle centres.
  const [nodeSizes, setNodeSizes] = useState<Record<string, { w: number; h: number; x: number; y: number }>>({})
  useEffect(() => {
    if (typeof ResizeObserver === "undefined" || typeof MutationObserver === "undefined") return
    type Box = { w: number; h: number; x: number; y: number }
    let frame = 0
    const observed = new Set<HTMLElement>()
    const measure = () => {
      frame = 0
      const next: Record<string, Box> = {}
      for (const el of observed) {
        if (!el.isConnected) {
          resize.unobserve(el)
          observed.delete(el)
        }
      }
      document.querySelectorAll<HTMLElement>("[data-canvas-node]").forEach((el) => {
        if (!observed.has(el)) {
          observed.add(el)
          resize.observe(el)
        }
        const id = el.dataset.canvasNode
        const surface = el.querySelector<HTMLElement>("[data-node-surface]") ?? el
        if (id) {
          next[id] = {
            w: surface.offsetWidth,
            h: surface.offsetHeight,
            x: surface === el ? 0 : surface.offsetLeft,
            y: surface === el ? 0 : surface.offsetTop,
          }
        }
      })
      setNodeSizes((prev) => {
        const keys = Object.keys(next)
        const same =
          keys.length === Object.keys(prev).length &&
          keys.every(
            (k) => prev[k]?.w === next[k].w && prev[k]?.h === next[k].h && prev[k]?.x === next[k].x && prev[k]?.y === next[k].y,
          )
        return same ? prev : next
      })
    }
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(measure)
    }
    const resize = new ResizeObserver(schedule)
    // Nodes can mount after this effect (seeded or loaded graphs, viewport swaps).
    const mutation = new MutationObserver(schedule)
    mutation.observe(canvasRef.current ?? document.body, { childList: true, subtree: true })
    schedule()
    return () => {
      cancelAnimationFrame(frame)
      resize.disconnect()
      mutation.disconnect()
    }
  }, [])
  const footprintOf = useCallback(
    (node: WorkflowNode) => {
      const m = node.type === "decision" ? undefined : nodeSizes[node.id]
      return m ? { w: m.w, h: m.h } : nodeFootprint(node.type)
    },
    [nodeSizes],
  )
  /** Top-left of the node's handle frame (surface), which may sit inside a taller wrapper. */
  const originOf = useCallback(
    (node: WorkflowNode) => {
      const m = node.type === "decision" ? undefined : nodeSizes[node.id]
      return m ? { x: node.position.x + m.x, y: node.position.y + m.y } : node.position
    },
    [nodeSizes],
  )

  // Handle node click - implements the click-to-select-then-click-to-connect pattern
// Simplified click - just select/deselect nodes
  const handleNodeClick = useCallback((clickedNodeId: string) => {
    setSelectedEdge(null)
    if (selectedNodeId === clickedNodeId) {
      setSelectedNodeId(null)
    } else {
      setSelectedNodeId(clickedNodeId)
    }
  }, [selectedNodeId])

  // Pointer position in graph coordinates: the canvas scrolls, so add its scroll offset.
  const toCanvasPoint = useCallback((clientX: number, clientY: number) => {
    const el = canvasRef.current
    if (!el) return null
    const rect = el.getBoundingClientRect()
    return { x: clientX - rect.left + el.scrollLeft, y: clientY - rect.top + el.scrollTop }
  }, [])

  // Handle connection handle drag start - supports both mouse and touch
  const handleConnectionDragStart = useCallback((nodeId: string, e: React.MouseEvent | React.TouchEvent) => {
    e.stopPropagation()
    setIsDraggingConnection(true)
    setDragSourceNodeId(nodeId)
    // Get clientX/Y from either mouse or touch event
    const clientX = 'touches' in e ? e.touches[0].clientX : e.clientX
    const clientY = 'touches' in e ? e.touches[0].clientY : e.clientY
    const point = toCanvasPoint(clientX, clientY)
    if (point) setDragMousePosition(point)
  }, [toCanvasPoint])

  // Handle mouse move during connection drag
  const handleConnectionDragMove = useCallback((e: React.MouseEvent) => {
    if (!isDraggingConnection) return
    const point = toCanvasPoint(e.clientX, e.clientY)
    if (point) setDragMousePosition(point)
  }, [isDraggingConnection, toCanvasPoint])

  // Handle drop on node to create connection
  const handleConnectionDrop = useCallback((targetNodeId: string) => {
    if (!isDraggingConnection || !dragSourceNodeId || dragSourceNodeId === targetNodeId) {
      setIsDraggingConnection(false)
      setDragSourceNodeId(null)
      setDragMousePosition(null)
      return
    }
    
    // Check if already connected
    const alreadyConnected = areNodesConnected(dragSourceNodeId, targetNodeId)
    if (!alreadyConnected) {
      // Create connection
      setNodes((prev) =>
        prev.map((n) =>
          n.id === dragSourceNodeId
            ? { ...n, connections: [...n.connections, targetNodeId] }
            : n
        )
      )
      toast.success("Steps connected", {
        description: `Connection created successfully`
      })
    }
    
    setIsDraggingConnection(false)
    setDragSourceNodeId(null)
    setDragMousePosition(null)
  }, [isDraggingConnection, dragSourceNodeId, areNodesConnected])

  // Handle mouse up anywhere to cancel drag
  const handleConnectionDragEnd = useCallback(() => {
    if (isDraggingConnection) {
      setIsDraggingConnection(false)
      setDragSourceNodeId(null)
      setDragMousePosition(null)
    }
  }, [isDraggingConnection])

  // Handle dialog confirmation
  const handleDialogConfirm = useCallback(() => {
    if (!pendingConnection) return
    
    const { from, to } = pendingConnection
    
    if (dialogType === "connect") {
      // Create connection from -> to
      setNodes((prev) =>
        prev.map((n) =>
          n.id === from
            ? { ...n, connections: [...n.connections, to] }
            : n
        )
      )
      toast.success("Steps connected")
    } else {
      // Remove connection (check both directions)
      setNodes((prev) =>
        prev.map((n) => {
          if (n.id === from && n.connections.includes(to)) {
            return { ...n, connections: n.connections.filter((c) => c !== to) }
          }
          if (n.id === to && n.connections.includes(from)) {
            return { ...n, connections: n.connections.filter((c) => c !== from) }
          }
          return n
        })
      )
      toast.success("Steps disconnected")
    }
    
    // Clear state
    setDialogOpen(false)
    setPendingConnection(null)
    setSelectedNodeId(null)
  }, [dialogType, pendingConnection])

  // Handle dialog cancel
  const handleDialogCancel = useCallback(() => {
    setDialogOpen(false)
    setPendingConnection(null)
    setSelectedNodeId(null)
    toast("Connection cancelled")
  }, [])

  // Click-and-drag on empty canvas pans the view (the canvas is the scroll container).
  const [isPanning, setIsPanning] = useState(false)
  const panRef = useRef<{ x: number; y: number; left: number; top: number; moved: boolean } | null>(null)
  const suppressCanvasClickRef = useRef(false)

  const handleCanvasPanStart = useCallback((e: React.MouseEvent) => {
    if (e.button !== 0 && e.button !== 1) return
    const target = e.target as HTMLElement
    if (target.closest("[data-canvas-node], button, a, input, textarea, select, [role=button], svg, [data-no-pan]")) return
    const el = canvasRef.current
    if (!el) return
    e.preventDefault()
    panRef.current = { x: e.clientX, y: e.clientY, left: el.scrollLeft, top: el.scrollTop, moved: false }
    setIsPanning(true)
  }, [])

  useEffect(() => {
    if (!isPanning) return
    const onMove = (e: MouseEvent) => {
      const pan = panRef.current
      const el = canvasRef.current
      if (!pan || !el) return
      const dx = e.clientX - pan.x
      const dy = e.clientY - pan.y
      if (!pan.moved && Math.hypot(dx, dy) > 4) pan.moved = true
      if (pan.moved) {
        el.scrollLeft = pan.left - dx
        el.scrollTop = pan.top - dy
      }
    }
    const onUp = () => {
      // A drag that moved is a pan, not a click on empty canvas.
      suppressCanvasClickRef.current = panRef.current?.moved ?? false
      panRef.current = null
      setIsPanning(false)
    }
    window.addEventListener("mousemove", onMove)
    window.addEventListener("mouseup", onUp)
    return () => {
      window.removeEventListener("mousemove", onMove)
      window.removeEventListener("mouseup", onUp)
    }
  }, [isPanning])

  // A step just added opens its settings beside the canvas; keep the step itself in what is left of the view.
  const seenStepsRef = useRef<Set<string>>(new Set())
  useEffect(() => {
    const added = nodes.filter((n) => !seenStepsRef.current.has(n.id))
    seenStepsRef.current = new Set(nodes.map((n) => n.id))
    const step = added.length === 1 && added[0].id === selectedNodeId ? stepBox(added[0]) : null
    if (!step) return
    // Once the panel has finished opening, so the width is the final one.
    window.setTimeout(() => {
      const el = canvasRef.current
      if (!el) return
      const to = scrollToShow(step, { left: el.scrollLeft, top: el.scrollTop, w: el.clientWidth, h: el.clientHeight })
      el.scrollTo({ ...to, behavior: "smooth" })
    }, 300)
  }, [nodes, selectedNodeId])

  // Bring every step into view: centre the graph, or align its top-left when it is larger than the view.
  const fitCanvasToNodes = useCallback(() => {
    const el = canvasRef.current
    if (!el || nodes.length === 0) return
    const minX = Math.min(...nodes.map((n) => n.position.x))
    const minY = Math.min(...nodes.map((n) => n.position.y))
    const maxX = Math.max(...nodes.map((n) => n.position.x + footprintOf(n).w))
    const maxY = Math.max(...nodes.map((n) => n.position.y + footprintOf(n).h))
    const pad = 48
    const left = maxX - minX + pad * 2 <= el.clientWidth ? (minX + maxX) / 2 - el.clientWidth / 2 : minX - pad
    const top = maxY - minY + pad * 2 <= el.clientHeight ? (minY + maxY) / 2 - el.clientHeight / 2 : minY - pad
    el.scrollTo({ left: Math.max(0, left), top: Math.max(0, top), behavior: "smooth" })
  }, [nodes, footprintOf])

  // Scrollable graph area: the outermost steps plus room to pan past them.
  const canvasExtent = useMemo(() => {
    let w = 0
    let h = 0
    for (const n of nodes) {
      const size = footprintOf(n)
      w = Math.max(w, n.position.x + size.w)
      h = Math.max(h, n.position.y + size.h)
    }
    return { w: w + 480, h: h + 360 }
  }, [nodes, footprintOf])

  // Handle canvas click - deselect and close the inspector (clicking outside it)
  const handleCanvasClick = useCallback((e: React.MouseEvent) => {
    if (suppressCanvasClickRef.current) {
      suppressCanvasClickRef.current = false
      return
    }
    // A node click still bubbles here after the node selected itself on mouseup.
    if ((e.target as HTMLElement).closest("[data-canvas-node]")) return
    if ((e.target as HTMLElement).closest("button, a, input, textarea, select, [role=button], [data-no-pan]")) return
    closeInspector()
  }, [closeInspector])

  // Handle showing node details (double-click)
  const handleShowDetails = useCallback((nodeId: string) => {
    setSelectedNodeId(nodeId)
  }, [])

  const handleDeleteNode = useCallback((nodeId: string) => {
    // Also remove any connections to this node
    setNodes((prev) => {
      const updated = prev
        .filter((n) => n.id !== nodeId)
        .map((n) => ({
          ...n,
          connections: n.connections.filter((c) => c !== nodeId),
        }))
      return updated
    })
    if (selectedNodeId === nodeId) {
      setSelectedNodeId(null)
    }
  }, [selectedNodeId])

  const handleDuplicateNode = useCallback((nodeId: string) => {
    setNodes((prev) => {
      const source = prev.find((n) => n.id === nodeId)
      if (!source) return prev
      const copyId =
        typeof crypto !== "undefined" && "randomUUID" in crypto
          ? crypto.randomUUID()
          : `node-${Date.now()}`
      const clone: WorkflowNode = {
        ...source,
        id: copyId,
        name: `${source.name} (copy)`,
        // Independent wiring — never share connections with the original.
        connections: [],
        position: {
          x: (source.position?.x || 0) + 40,
          y: (source.position?.y || 0) + 40,
        },
        config: source.config ? { ...source.config } : source.config,
      }
      return [...prev, clone]
    })
  }, [])

  const handleUpdateNode = useCallback((updates: Partial<WorkflowNode>) => {
    if (!selectedNodeId) return
    setNodes((prev) =>
      prev.map((n) => (n.id === selectedNodeId ? { ...n, ...updates } : n))
    )
  }, [selectedNodeId])

  const handleDragNode = useCallback((nodeId: string, position: { x: number; y: number }) => {
    setNodes((prev) =>
      prev.map((n) => (n.id === nodeId ? { ...n, position } : n))
    )
  }, [])

  const addNode = useCallback(
    (
      type: NodeType,
      name: string,
      description?: string,
      extras?: { config?: Record<string, unknown>; vendor?: string; selectedAction?: string },
    ) => {
      const bind =
        type === "connector"
          ? resolveConnectorBind({
              vendor: extras?.vendor,
              selectedAction: extras?.selectedAction,
              config: extras?.config,
            })
          : null
      const newNode: WorkflowNode = {
        id: `node-${Date.now()}`,
        type,
        name,
        description,
        config: bind ? connectorConfigWithBind(extras?.config, bind) : extras?.config || {},
        position: newStepPosition(),
        connections: [],
        ...(bind?.vendor || extras?.vendor ? { vendor: bind?.vendor || extras?.vendor } : {}),
        ...(bind?.selectedAction || extras?.selectedAction
          ? { selectedAction: bind?.selectedAction || extras?.selectedAction }
          : {}),
      }
      setNodes((prev) => [...prev, newNode])
      setSelectedNodeId(newNode.id)
    },
    [],
  )

  const addExistingAgentNode = useCallback(
    (agent: BuilderOrgAgent) => {
      addNode("agent", agent.name, agentLibrarySubtitle(agent), {
        config: agentNodeConfig(agent),
      })
    },
    [addNode],
  )

  const addSourceNode = useCallback((source: { id: string; name: string; type?: string }) => {
    const newNode: WorkflowNode = {
      id: nextGeneratedNodeId(),
      type: "source",
      name: source.name,
      description: source.type || "Data source",
      config: {
        source_id: source.id,
        ...(source.type ? { source_type: source.type } : {}),
      },
      position: newStepPosition(),
      connections: [],
      state: "idle",
    }
    setNodes((prev) => [...prev, newNode])
    setSelectedNodeId(newNode.id)
  }, [])

  const handleCanvasDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault()
    const raw = e.dataTransfer.getData("application/gravitre-node")
    if (!raw) return
    try {
      const payload = JSON.parse(raw) as {
        type: NodeType
        name: string
        description?: string
        vendor?: string
        selectedAction?: string
        config?: Record<string, unknown>
      }
      const point = toCanvasPoint(e.clientX, e.clientY)
      if (!point) return
      const newNode: WorkflowNode = {
        id: `node-${Date.now()}`,
        type: payload.type,
        name: payload.name,
        description: payload.description,
        config: payload.config || {},
        position: {
          x: Math.max(40, point.x - 80),
          y: Math.max(40, point.y - 40),
        },
        connections: [],
        ...(payload.vendor ? { vendor: payload.vendor } : {}),
        ...(payload.selectedAction ? { selectedAction: payload.selectedAction } : {}),
      }
      setNodes((prev) => [...prev, newNode])
      setSelectedNodeId(newNode.id)
    } catch {
      // ignore malformed drag payloads
    }
  }, [toCanvasPoint])

  const applyMesonSuggestion = useCallback(
    (suggestion: MesonSuggestion) => {
      const maxX = nodes.length ? Math.max(...nodes.map((n) => n.position.x)) : 200
      switch (suggestion.id) {
        case "setup-enrichment-workflow": {
          const result = applyEnrichmentWorkflowSetup(nodes, orgAgents)
          if (result.changed) {
            setNodes(result.nodes)
            toast.success("Enrichment setup applied", {
              description: result.agentName
                ? `Bound ${result.agentName} and filled missing instructions.`
                : "Filled missing Apollo/Clay/HubSpot instructions.",
            })
          } else {
            toast.info("Enrichment already configured", {
              description: "Agents and instructions look complete on this canvas.",
            })
          }
          break
        }
        case "tip-enrichment-apollo-list":
        case "tip-enrichment-hubspot-list":
        case "tip-enrichment-preview":
        case "tip-human-checkpoint":
        case "tip-channel-routing":
        case "tip-name-data-labels":
        case "tip-hubspot-idempotency":
          toast.info(suggestion.label, { description: suggestion.reason })
          break
        case "add-slack":
          setNodes((prev) => [
            ...prev,
            {
              id: nextGeneratedNodeId(),
              type: "connector",
              name: suggestion.label,
              description: suggestion.reason,
              config: {},
              position: { x: maxX + 100, y: 200 },
              connections: [],
              vendor: "slack",
              selectedAction: "send_message",
            },
          ])
          break
        case "add-validation":
        case "add-validation-after-ingest":
          setNodes((prev) => [
            ...prev,
            {
              id: nextGeneratedNodeId(),
              type: "agent",
              name: suggestion.label,
              description: suggestion.reason,
              config: {},
              position: { x: maxX + 100, y: 150 },
              connections: [],
            },
          ])
          break
        case "add-decision":
          setNodes((prev) => [
            ...prev,
            {
              id: nextGeneratedNodeId(),
              type: "decision",
              name: suggestion.label,
              description: suggestion.reason,
              config: {},
              position: { x: maxX + 100, y: 150 },
              connections: [],
              decisionConfig: {
                objective: "Route to the appropriate next step based on data",
                strategy: "ai-assisted",
              },
              outputPaths: [
                { id: "path-a", label: "Primary path" },
                { id: "path-b", label: "Alternate path" },
              ],
            },
          ])
          break
        case "add-lead-routing":
          setNodes((prev) => [
            ...prev,
            {
              id: nextGeneratedNodeId(),
              type: "decision",
              name: suggestion.label,
              description: suggestion.reason,
              config: {},
              position: { x: maxX + 100, y: 150 },
              connections: [],
              decisionConfig: {
                objective: "Determine if lead is high value based on engagement and profile",
                strategy: "ai-assisted",
                inputSources: ["Previous node outputs", "CRM data"],
              },
              outputPaths: [
                { id: "high", label: "High value", condition: "score > 80" },
                { id: "medium", label: "Medium value", condition: "score >= 40" },
                { id: "low", label: "Low value", condition: "score < 40", isDefault: true },
              ],
            },
          ])
          break
        default:
          if (suggestion.id.startsWith("tip-")) {
            toast.info(suggestion.label, { description: suggestion.reason })
            break
          }
          addNode(suggestion.nodeType as NodeType, suggestion.label, suggestion.reason)
      }
    },
    [addNode, nodes, orgAgents]
  )

  const dismissSuggestion = useCallback(
    (suggestionId: string) => {
      void mesonApi
        .feedback({
          suggestionId,
          action: "dismissed",
          workflowId: canPersist ? id : undefined,
        })
        .catch(() => {})
    },
    [canPersist, id]
  )

  const acceptSuggestion = useCallback(
    (suggestion: MesonSuggestion) => {
      applyMesonSuggestion(suggestion)
      void mesonApi
        .feedback({
          suggestionId: suggestion.id,
          action: "accepted",
          workflowId: canPersist ? id : undefined,
        })
        .catch(() => {})
      if (
        !suggestion.id.startsWith("tip-") &&
        suggestion.id !== "setup-enrichment-workflow"
      ) {
        toast.success("Step added to workflow")
      }
    },
    [applyMesonSuggestion, canPersist, id]
  )

  const applyInsight = useCallback(
    (insight: MesonInsight) => {
      switch (insight.id) {
        case "draft-workflows":
        case "publish-this-workflow":
          setSettingsName(workflowMeta.name)
          setSettingsDescription(workflowMeta.description || "")
          setSettingsOpen(true)
          toast.info("Review workflow settings", {
            description: "Publish when validation passes.",
          })
          break
        case "run-success-rate":
        case "workflow-run-success-rate":
          router.push("/runs")
          toast.info("Review recent runs", {
            description: "Check failing steps and connector health.",
          })
          break
        case "open-failure-alerts":
        case "workflow-failure-alerts":
          router.push("/metrics")
          toast.info("Review failure predictions", {
            description: "Inspect open alerts before the next production run.",
          })
          break
        default:
          if (insight.id.startsWith("workflow-last-failed")) {
            const runId = insight.id.replace("workflow-last-failed-", "")
            if (runId && runId !== "workflow-last-failed") {
              router.push(`/runs/${runId}`)
            } else {
              router.push("/runs")
            }
            toast.info(insight.title, { description: insight.summary })
            break
          }
          toast.info(insight.title, { description: insight.summary })
          break
      }
      void mesonApi
        .feedback({
          suggestionId: insight.id,
          action: "accepted",
          workflowId: canPersist ? id : undefined,
        })
        .catch(() => {})
    },
    [canPersist, id, router, workflowMeta.description, workflowMeta.name]
  )

  const fixAlert = useCallback(
    (alert: MesonAlert) => {
      if (alert.actionType === "setup-enrichment") {
        const result = applyEnrichmentWorkflowSetup(nodes, orgAgents)
        if (result.changed) {
          setNodes(result.nodes)
          toast.success("Enrichment setup applied", {
            description: alert.message,
          })
        } else {
          toast.info("Already configured", { description: alert.message })
        }
      } else if (alert.actionType === "select-node" && alert.actionTarget) {
        setSelectedNodeId(alert.actionTarget)
        toast.info("Open the incomplete step", { description: alert.title })
      } else {
        const target =
          alert.actionTarget ??
          (alert.id.startsWith("connector-auth-")
            ? `/connectors/${alert.id.replace("connector-auth-", "")}`
            : alert.id.startsWith("run-failed-")
              ? `/runs/${alert.id.replace("run-failed-", "")}`
              : null)
        if (target && target.startsWith("/")) {
          router.push(target)
          toast.info(alert.fixLabel ?? "Opening fix flow", { description: alert.title })
        } else {
          router.push("/metrics")
          toast.info("Review workflow health", { description: alert.message })
        }
      }
      // Persist dismissal so Review/Apply does not reappear after refetch.
      const looksLikeFailureAlertId =
        /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(alert.id)
      if (looksLikeFailureAlertId) {
        void workflowsApi.dismissFailurePrediction(alert.id).catch(() => {})
      }
      void mesonApi
        .feedback({
          suggestionId: alert.id,
          action: "accepted",
          workflowId: canPersist ? id : undefined,
        })
        .catch(() => {})
    },
    [canPersist, id, nodes, orgAgents, router],
  )

  // Handle save workflow
  const handleSave = useCallback(async () => {
    if (!canPersist) {
      toast.info("Demo mode", {
        description: "Create a real workflow to enable saving. Go to Workflows → New."
      })
      return
    }

    // G1: block save when connector steps would compile to a noop or hit a
    // disconnected vendor, so operators never ship a silently broken workflow.
    if (connectorBlockingIssues.length > 0) {
      const first = connectorBlockingIssues[0]
      toast.error(`Fix ${connectorBlockingIssues.length} connector ${connectorBlockingIssues.length === 1 ? "issue" : "issues"} before saving`, {
        description: `${first.nodeName}: ${first.message}`,
      })
      return
    }

    if (persistenceLock.current || isLoadingGraph || loadError) return
    if (nodes.length === 0) {
      toast.info("Add a step first", { description: "Choose one under Add to canvas." })
      return
    }
    persistenceLock.current = true
    setIsSaving(true)
    try {
      const result = await saveBuilderGraph(id, nodes, {
        name: settingsName || workflowMeta.name,
        description: settingsDescription || workflowMeta.description,
      })
      setLastSavedAt(new Date())
      toast.success("Workflow saved", {
        description: `${result.stepCount} ${result.stepCount === 1 ? "step" : "steps"} saved`
      })
    } catch (err) {
      console.error("[WorkflowBuilder] Save failed:", err)
      const problem = saveProblem(err instanceof Error ? err.message : "Try again.", nodes)
      if (problem.nodeId) setSelectedNodeId(problem.nodeId)
      toast.error("The workflow wasn’t saved", { description: problem.message })
    } finally {
      persistenceLock.current = false
      setIsSaving(false)
    }
  }, [isLoadingGraph, loadError, canPersist, id, nodes, settingsName, settingsDescription, workflowMeta.name, workflowMeta.description, connectorBlockingIssues])
  const handlePreview = useCallback(async () => {
    if (!canPersist) {
      toast.info("Save this workflow first", {
        description: "Then you can do a test run.",
      })
      return
    }

    // G1: don't preview a workflow that has connector steps which would compile
    // to a noop — the dry-run would be misleading.
    if (connectorBlockingIssues.length > 0) {
      const first = connectorBlockingIssues[0]
      toast.error(`Fix ${connectorBlockingIssues.length} connector ${connectorBlockingIssues.length === 1 ? "issue" : "issues"} before previewing`, {
        description: `${first.nodeName}: ${first.message}`,
      })
      return
    }

    if (persistenceLock.current || isLoadingGraph || loadError) return
    if (nodes.length === 0) {
      toast.info("Add a step first", { description: "Choose one under Add to canvas." })
      return
    }
    persistenceLock.current = true
    setIsSaving(true)
    let saved = false
    try {
      await saveBuilderGraph(id, nodes, {
        name: settingsName || workflowMeta.name,
        description: settingsDescription || workflowMeta.description,
      })
      setLastSavedAt(new Date())
      saved = true
      const dryRun = await previewWorkflow(id)
      setPrefetchedDryRun(dryRun)
      setIntelligenceInitialTab("dryrun")
      setIntelligenceSession((value) => value + 1)
      setIntelligenceOpen(true)
    } catch (err) {
      console.error("[WorkflowBuilder] Preview save failed:", err)
      const problem = saveProblem(err instanceof Error ? err.message : "Try again.", nodes)
      if (problem.nodeId) setSelectedNodeId(problem.nodeId)
      toast.error(saved ? "The workflow is saved, but the preview failed" : "The workflow wasn’t saved, so there’s no preview", { description: problem.message })
    } finally {
      persistenceLock.current = false
      setIsSaving(false)
    }
  }, [isLoadingGraph, loadError, canPersist, id, nodes, settingsName, settingsDescription, workflowMeta.name, workflowMeta.description, connectorBlockingIssues])

  // Handle run workflow with live run polling (STA-166)
  const handleRun = useCallback(async () => {
    if (persistenceLock.current || isLoadingGraph || loadError) return
    if (!canPersist) {
      toast.message("Save this workflow before running it", { description: "Nothing has run." })
      return
    }
    if (nodes.length === 0) {
      toast.info("Add a step first", { description: "Choose one under Add to canvas. Nothing has run." })
      return
    }
    const finishExecution = (snapshot: RunMonitorSnapshot, runId: string) => {
      setIsExecuting(false)
      setIsRunning(false)
      const status = snapshot.status.toLowerCase()
      if (status === "awaiting_approval") {
        setExecutionStatus("waiting")
        toast.message("Waiting for approval", {
          description: "The run is waiting for someone to approve a step.",
          action: {
            label: "View run",
            onClick: () => router.push(`/runs/${runId}`),
          },
        })
        return
      }
      if (status === "pending_approval") {
        setExecutionStatus("waiting")
        toast.message("Waiting for approval", {
          description: "The run starts once someone approves it.",
          action: {
            label: "Open approvals",
            onClick: () => router.push(`/approvals?id=${runId}`),
          },
        })
        return
      }
      if (status === "paused") {
        setExecutionStatus("paused")
        toast.message("Workflow paused", {
          description: "Open the run to see where it stopped.",
          action: {
            label: "View run",
            onClick: () => router.push(`/runs/${runId}`),
          },
        })
        return
      }
      if (status === "cancelled" || status === "canceled") {
        setExecutionStatus("cancelled")
        setExecutionError(snapshot.errorMessage ?? "The run was cancelled.")
        toast.error("Workflow cancelled", {
          description: snapshot.errorMessage ?? "Steps that already finished are not undone.",
        })
        return
      }
      const failed =
        status === "failed" ||
        snapshot.steps.some((step) => step.status.toLowerCase() === "failed")
      if (failed) {
        const message = formatFailedStepMessage(snapshot, nodes)
        const failedNodeId = resolveFailedStepNodeId(snapshot, nodes)
        if (failedNodeId) {
          setSelectedNodeId(failedNodeId)
        }
        setExecutionStatus("error")
        setExecutionError(message)
        toast.error("Workflow run failed", {
          description: message,
          action: {
            label: "View run",
            onClick: () => router.push(`/runs/${runId}`),
          },
        })
        return
      }
      if (!["completed", "success", "succeeded"].includes(status)) {
        setExecutionStatus("waiting")
        toast.message("Check this run", {
          description: snapshot.status ? `Last status: ${runStatusLabel(snapshot.status)}` : "Its status wasn't reported.",
          action: { label: "View run", onClick: () => router.push(`/runs/${runId}`) },
        })
        return
      }
      setExecutionStatus("completed")
      toast.success("Run finished", {
        description: "Open the run to see its results.",
        action: {
          label: "View run",
          onClick: () => router.push(`/runs/${runId}`),
        },
      })
    }

    // For UUID workflows, save first then execute via API
    if (canPersist) {
    persistenceLock.current = true
    setIsRunning(true)
    let saved = false
    try {
      await saveBuilderGraph(id, nodes, {
        name: settingsName || workflowMeta.name,
        description: settingsDescription || workflowMeta.description,
      })
      saved = true
      setLastSavedAt(new Date())

      const response = await executeWorkflow(id)
      setLastRunId(response.run_id)
      if (response.unconfirmed) toast.warning("Start not confirmed", { description: response.unconfirmed })

      if (response.status === "pending_approval") {
        setIsExecuting(false)
        setIsRunning(false)
        setExecutionStatus("waiting")
        toast.message("Waiting for approval", {
          description: "Your run was saved and queued for review.",
          action: {
            label: "Open approvals",
            onClick: () => router.push(`/approvals?id=${response.run_id}`),
          },
        })
        return
      }

      const inlineErrors = (response.errors ?? []).filter(Boolean)
      if (inlineErrors.length > 0 && response.status === "failed") {
        setIsExecuting(false)
        setIsRunning(false)
        setExecutionStatus("error")
        setExecutionError(inlineErrors.join(" · "))
        toast.error("Workflow run failed", {
          description: inlineErrors.join(" · "),
          action: {
            label: "View run",
            onClick: () => router.push(`/runs/${response.run_id}`),
          },
        })
        return
      }

      setIsExecuting(true)
      setExecutionStatus("running")
      setExecutionStartTime(Date.now())
      setExecutionStep(0)
      setExecutionError(null)
      setNodes((prev) => prev.map((node) => ({ ...node, state: "idle" as NodeState })))

      const inlineSteps = mapExecuteSteps((response.steps ?? []) as Array<Record<string, unknown>>)
      if (inlineSteps.length > 0 && isTerminalRunStatus(response.status)) {
        const snapshot: RunMonitorSnapshot = {
          runId: response.run_id,
          status: response.status,
          steps: inlineSteps,
        }
        setNodes((prev) => applyRunStepsToNodes(prev, inlineSteps))
        setExecutionStep(countActiveRunSteps(inlineSteps))
        finishExecution(snapshot, response.run_id)
        return
      }

      const snapshot = await pollWorkflowRun(
        response.run_id,
        (update) => {
          setNodes((prev) => applyRunStepsToNodes(prev, update.steps))
          setExecutionStep(Math.max(1, countActiveRunSteps(update.steps)))
          if (update.status.toLowerCase() === "failed") {
            setExecutionError(update.errorMessage ?? "Workflow run failed")
          }
        },
        { intervalMs: 1500, timeoutMs: 120000 }
      )
      finishExecution(snapshot, response.run_id)
    } catch (err) {
      console.error("[WorkflowBuilder] Execute failed:", err)
      setIsExecuting(false)
      setIsRunning(false)
      setExecutionStatus("error")
      const failed = err instanceof Error ? err.message : "The run failed. Open run history to check it."
      const problem = saved ? { message: failed } : saveProblem(failed, nodes)
      if ("nodeId" in problem && problem.nodeId) setSelectedNodeId(problem.nodeId)
      const message = problem.message
      setExecutionError(message)
      const payload =
        err instanceof ApiRequestError && err.payload && typeof err.payload === "object"
          ? (err.payload as {
              detail?: { active_run_id?: string }
              details?: { active_run_id?: string }
            })
          : undefined
      const blockedId =
        (typeof payload?.detail?.active_run_id === "string" && payload.detail.active_run_id) ||
        (typeof payload?.details?.active_run_id === "string" && payload.details.active_run_id) ||
        null
      toast.error(saved ? "Run failed" : "The workflow wasn’t saved, so it didn’t run", {
        description: message,
        action: blockedId
          ? {
              label: "Open run",
              onClick: () => router.push(`/runs/${blockedId}`),
            }
          : undefined,
      })
    } finally {
      persistenceLock.current = false
    }
    return
  }
  
  }, [isLoadingGraph, loadError, canPersist, id, nodes, settingsName, settingsDescription, workflowMeta.name, workflowMeta.description, router])
  
  const handlePauseRun = useCallback(async () => {
    if (!lastRunId) return
    setIsInterrupting(true)
    try {
      await runsApi.pause(lastRunId)
      toast.success(interruptRequestedMessage("pause"), { description: interruptRequestedDescription() })
    } catch (err) {
      toast.error("Pause failed", {
        description: err instanceof Error ? err.message : "Could not pause run",
      })
    } finally {
      setIsInterrupting(false)
    }
  }, [lastRunId])

  const handleCancelRun = useCallback(async () => {
    if (!lastRunId) return
    setIsInterrupting(true)
    try {
      await runsApi.cancel(lastRunId)
      toast.success(interruptRequestedMessage("cancel"), { description: interruptRequestedDescription() })
    } catch (err) {
      toast.error("Cancel failed", {
        description: err instanceof Error ? err.message : "Could not cancel run",
      })
    } finally {
      setIsInterrupting(false)
    }
  }, [lastRunId])

  // Reset execution state
  const handleResetExecution = useCallback(() => {
    setIsExecuting(false)
    setExecutionStep(0)
    setExecutionStatus("idle")
    setExecutionError(null)
    setExecutionElapsed(0)
    setExecutionStartTime(null)
    
// Reset all node states to idle and clear decision reasoning
  setNodes((prev) =>
  prev.map((n) => ({ 
    ...n, 
    state: "idle" as NodeState,
    decisionConfig: n.decisionConfig ? { ...n.decisionConfig, reasoning: undefined } : undefined
  }))
    )
  }, [])

  // Handle opening the library panel with auto-close
  const openLibraryPanel = useCallback(() => {
    // Clear any existing timer
    if (libraryPanelTimerRef.current) {
      clearTimeout(libraryPanelTimerRef.current)
    }
    setLibraryPanelOpen(true)
    // Auto-close after 5 seconds (giving user time to browse)
    libraryPanelTimerRef.current = setTimeout(() => {
      setLibraryPanelOpen(false)
    }, 5000)
  }, [])

  const closeLibraryPanel = useCallback(() => {
    if (libraryPanelTimerRef.current) {
      clearTimeout(libraryPanelTimerRef.current)
    }
    setLibraryPanelOpen(false)
  }, [])

  // Keep panel open while hovering/interacting
  const resetPanelTimer = useCallback(() => {
    if (libraryPanelTimerRef.current) {
      clearTimeout(libraryPanelTimerRef.current)
    }
    libraryPanelTimerRef.current = setTimeout(() => {
      setLibraryPanelOpen(false)
    }, 5000)
  }, [])

  // Cleanup timer on unmount
  useEffect(() => {
    return () => {
      if (libraryPanelTimerRef.current) {
        clearTimeout(libraryPanelTimerRef.current)
      }
    }
  }, [])

  // Calculate connections
  const connections: { from: WorkflowNode; to: WorkflowNode }[] = []
  nodes.forEach((node) => {
    node.connections.forEach((connId) => {
      const toNode = nodes.find((n) => n.id === connId)
      if (toNode) {
        connections.push({ from: node, to: toNode })
      }
    })
  })

  const mesonPanel = (
    <MesonCopilotPanel
      open={mesonPanelOpen}
      embedded
      onClose={closeInspector}
      workflowId={id}
      canPersist={canPersist}
      nodes={nodes.map((n) => ({
        id: n.id,
        type: n.type,
        name: n.name,
        vendor: n.vendor,
        selectedAction: n.selectedAction,
        description: n.description,
        position: n.position,
        config: n.config,
      }))}
      edges={nodes.flatMap((n) =>
        n.connections.map((to) => ({
          id: `${n.id}-${to}`,
          from: n.id,
          to,
        })),
      )}
      orgConnectors={orgConnectors.map((c) => ({
        id: c.id,
        vendor: c.vendor,
        type: (c as { type?: string }).type,
        status: c.status,
      }))}
      onAcceptSuggestion={acceptSuggestion}
      onDismissSuggestion={dismissSuggestion}
      onApplyInsight={applyInsight}
      onFixAlert={fixAlert}
      crossWorkflowSignals={(nodeReliabilityData?.crossWorkflow ?? []).map((row) => ({
        message: row.message,
        count: row.count,
      }))}
      onEditApplied={async () => {
        if (!canPersist) return
        try {
          const result = await loadBuilderGraph(id)
          if (result?.nodes?.length) {
            setNodes(result.nodes)
            setWorkflowMeta(result.meta)
          }
        } catch (err) {
          console.error("[WorkflowBuilder] reload after Meson edit failed:", err)
        }
      }}
    />
  )

  const renderConfigPanel = (inline: boolean) => (
    <ConfigPanel
      node={selectedNode}
      onClose={() => setSelectedNodeId(null)}
      onUpdate={handleUpdateNode}
      onDuplicate={
        selectedNodeId ? () => handleDuplicateNode(selectedNodeId) : undefined
      }
      onDelete={selectedNodeId ? () => handleDeleteNode(selectedNodeId) : undefined}
      orgAgents={orgAgents}
      orgConnectors={orgConnectors}
      actionCatalog={actionCatalogData ?? null}
      lastRunId={lastRunId}
      inline={inline}
      allNodes={nodes}
    />
  )

  return (
    <AppShell>
      <div className="flex h-full flex-col" data-composition="create">
        {/* Loading state */}
        {isLoadingGraph && (
          <div className="flex-1 flex items-center justify-center bg-background">
            <div className="flex flex-col items-center gap-4">
              <Spinner size="lg" />
              <p className="text-sm text-muted-foreground">Loading workflow...</p>
            </div>
          </div>
        )}
        
        {/* Load error state */}
        {loadError && !isLoadingGraph && (
          <div className="flex-1 flex items-center justify-center bg-background">
            <div className="flex flex-col items-center gap-4 text-center max-w-md px-4">
              <Illustration name="moment-error" width={180} />
              <div>
                <p className="font-medium text-foreground">Failed to load workflow</p>
                <p className="text-sm text-muted-foreground mt-1">{loadError}</p>
              </div>
              <div className="flex gap-2">
                <Button variant="outline" onClick={() => router.push("/workflows")}>
                  <ArrowLeft className="h-4 w-4 mr-2" />
                  Back to workflows
                </Button>
                <Button onClick={() => window.location.reload()}>
                  <RefreshCw className="h-4 w-4 mr-2" />
                  Retry
                </Button>
              </div>
            </div>
          </div>
        )}
        
        {/* Main builder UI */}
        {!isLoadingGraph && !loadError && (
          <>
        {showSuggestionEvidence && suggestionIdParam ? (
          <div className="flex-shrink-0 border-b border-border bg-card/50 px-3 md:px-4 py-3">
            <IntegrationSuggestionEvidenceBanner
              suggestionId={suggestionIdParam}
              onDismiss={() => setShowSuggestionEvidence(false)}
            />
          </div>
        ) : null}
        {/* Workflow identity bar */}
        <div
          data-review-surface="workflow-identity"
          className="flex h-12 flex-shrink-0 items-center justify-between gap-3 border-b border-[color:var(--g-border-subtle)] bg-[color:var(--g-chrome)] px-2 md:px-4"
        >
          <div className="flex min-w-0 items-center gap-2">
            <Link
              href="/workflows"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[5px] text-muted-foreground transition-colors hover:bg-[color:var(--g-chrome-hover)] hover:text-foreground lg:hidden"
              title="Back to workflows"
              aria-label="Back to workflows"
            >
              <ArrowLeft className="h-4 w-4" />
            </Link>
            <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5 text-[13px]">
              <Link href="/workflows" className="hidden shrink-0 text-muted-foreground transition-colors hover:text-foreground lg:inline">
                Workflows
              </Link>
              <ChevronRight aria-hidden className="hidden h-3.5 w-3.5 shrink-0 text-muted-foreground lg:inline" />
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button
                    className="group flex min-w-0 items-center gap-1.5 rounded-[5px] px-1.5 py-1 transition-colors hover:bg-[color:var(--g-chrome-hover)]"
                    title="Switch workflow"
                  >
                    <span className="truncate text-[15px] font-semibold tracking-[-0.01em] text-foreground max-w-[150px] sm:max-w-[240px] xl:max-w-[320px] font-sans">
                      {workflowMeta.name}
                    </span>
                    <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground transition-colors group-hover:text-foreground" />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" className="w-64">
                  <div className="px-2 py-1.5 text-xs font-medium text-muted-foreground">Recent workflows</div>
                  <DropdownMenuSeparator />
                  {recentWorkflows.length === 0 ? (
                    <div className="px-2 py-2 text-xs text-muted-foreground">
                      No other saved workflows yet.
                    </div>
                  ) : (
                    recentWorkflows.map((workflow) => (
                      <DropdownMenuItem key={workflow.id} asChild>
                        <Link href={`/workflows/${workflow.id}/builder`} className="flex items-center gap-2">
                          <Workflow className="h-3.5 w-3.5 text-muted-foreground" />
                          <span className="truncate">{workflow.name}</span>
                          {workflow.environment === "production" || workflow.environment === "staging" ? (
                            <EnvironmentBadge environment={workflow.environment} className="ml-auto" />
                          ) : null}
                        </Link>
                      </DropdownMenuItem>
                    ))
                  )}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem asChild>
                    <Link href="/workflows" className="flex items-center gap-2">
                      <LayoutGrid className="h-3.5 w-3.5" />
                      <span>View all workflows</span>
                    </Link>
                  </DropdownMenuItem>
                  <DropdownMenuItem asChild>
                    <Link href="/workflows/new/builder" className="flex items-center gap-2">
                      <Plus className="h-3.5 w-3.5" />
                      <span>Create new workflow</span>
                    </Link>
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              <ChevronRight aria-hidden className="hidden h-3.5 w-3.5 shrink-0 text-muted-foreground xl:inline" />
              <span className="hidden shrink-0 text-muted-foreground xl:inline">Editor</span>
            </nav>
            <span aria-hidden className="mx-1 hidden h-4 w-px shrink-0 bg-[color:var(--g-border-default)] sm:block" />
            <div className="hidden min-w-0 items-center gap-3 sm:flex">
              <StatusBadge variant="muted" className="shrink-0">{runStatusLabel(workflowMeta.status)}</StatusBadge>
              {/* Only when it is known: a guess could make a live workflow look like a test one. */}
              {workflowMeta.environment === "production" || workflowMeta.environment === "staging" ? (
                <EnvironmentBadge environment={workflowMeta.environment} className="shrink-0" />
              ) : null}
              <span className="hidden shrink-0 font-mono text-xs font-medium text-muted-foreground md:inline">
                {workflowMeta.version || "v1"}
              </span>
              {lastSavedAt && (
                <span className="hidden shrink-0 text-xs text-muted-foreground lg:inline">
                  Saved {lastSavedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                </span>
              )}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              className="h-8 gap-2"
              onClick={handleSave}
              disabled={isSaving || isLoadingGraph || Boolean(loadError) || isRunning || connectorBlockingIssues.length > 0}
              aria-busy={isSaving}
              title={
                connectorBlockingIssues.length > 0
                  ? `Resolve ${connectorBlockingIssues.length} connector issue(s) before saving`
                  : undefined
              }
            >
              {isSaving ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Save className="h-3.5 w-3.5" />
              )}
              <span className="sr-only sm:not-sr-only">{isSaving ? "Saving..." : "Save"}</span>
              {connectorBlockingIssues.length > 0 && (
                <span className="ml-0.5 inline-flex items-center gap-1 font-mono text-xs font-medium text-[color:var(--warning)]">
                  <span aria-hidden className="size-1.5 rounded-full bg-[color:var(--g-approval)]" />
                  {connectorBlockingIssues.length}
                </span>
              )}
            </Button>
            <Button
              size="sm"
              className="h-8 gap-2"
              onClick={handleRun}
              disabled={isRunning || isLoadingGraph || Boolean(loadError) || isSaving}
              aria-busy={isRunning}
            >
              {isRunning ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5" />
              )}
              <span className="sr-only sm:not-sr-only">{isRunning ? "Starting..." : "Run"}</span>
            </Button>
          </div>
        </div>

        {/* Workflow toolbar */}
        <div
          role="toolbar"
          aria-label="Workflow tools"
          data-review-surface="workflow-toolbar"
          className="flex h-10 flex-shrink-0 items-stretch justify-between gap-4 border-b border-[color:var(--g-border-subtle)] bg-[color:var(--g-chrome)] px-2 md:px-4"
        >
          <div className="flex min-w-0 items-stretch gap-1 overflow-x-auto">
            {(
              [
                {
                  key: "editor",
                  label: "Editor",
                  icon: PenLine,
                  active: !inspectorOpen || inspectorMode === "configure",
                  onClick: () => changeInspectorMode("configure"),
                },
                {
                  key: "runs",
                  label: lastRunId ? "Last run" : "Runs",
                  icon: History,
                  active: false,
                  href: lastRunId ? `/runs/${lastRunId}` : "/runs",
                },
                {
                  key: "preview",
                  label: "Preview",
                  icon: FileSearch,
                  active: false,
                  onClick: handlePreview,
                  disabled: isSaving || isLoadingGraph || isRunning,
                },
                {
                  key: "trace",
                  label: "Trace",
                  icon: Activity,
                  active: (inspectorOpen && inspectorMode === "trace") || traceOverlay,
                  pressed: traceOverlay,
                  onClick: () => {
                    if (inspectorOpen && inspectorMode === "trace" && traceOverlay) {
                      setTraceOverlay(false)
                      closeInspector()
                    } else {
                      setTraceOverlay(true)
                      changeInspectorMode("trace")
                    }
                  },
                },
                {
                  key: "intelligence",
                  label: "Intelligence",
                  icon: GitBranch,
                  active: intelligenceOpen,
                  onClick: () => setIntelligenceOpen(true),
                  dialog: true,
                },
                {
                  key: "meson",
                  label: "Meson",
                  icon: Workflow,
                  active: mesonPanelOpen,
                  pressed: mesonPanelOpen,
                  onClick: toggleMesonPanel,
                  attention: mesonAttention && !mesonPanelOpen,
                },
                {
                  key: "settings",
                  label: "Settings",
                  icon: Settings,
                  active: settingsOpen,
                  onClick: () => {
                    setSettingsName(workflowMeta.name)
                    setSettingsDescription(workflowMeta.description || "")
                    setSettingsOpen(true)
                  },
                  dialog: true,
                },
              ] as Array<{
                key: string
                label: string
                icon: typeof Activity
                active: boolean
                pressed?: boolean
                onClick?: () => void
                href?: string
                disabled?: boolean
                dialog?: boolean
                attention?: boolean
              }>
            ).map((tool) => {
              const ToolIcon = tool.icon
              const toolClass = cn(
                "relative inline-flex shrink-0 items-center gap-1.5 px-2 text-[13px] font-medium transition-colors disabled:pointer-events-none disabled:opacity-50",
                "after:absolute after:inset-x-2 after:-bottom-px after:h-[2px] after:content-['']",
                tool.active
                  ? "text-foreground after:bg-[color:var(--g-text-primary)]"
                  : "text-muted-foreground hover:text-foreground after:bg-transparent",
              )
              const toolBody = (
                <>
                  <ToolIcon className="h-4 w-4" />
                  <span className="sr-only md:not-sr-only">{tool.label}</span>
                  {tool.active ? (
                    <span aria-hidden className="md:hidden">{tool.label}</span>
                  ) : null}
                  {tool.attention ? (
                    <span aria-hidden className="size-1.5 rounded-full bg-[color:var(--g-brand)]" />
                  ) : null}
                </>
              )
              if (tool.href) {
                return (
                  <Link key={tool.key} href={tool.href} title={tool.label} className={toolClass}>
                    {toolBody}
                  </Link>
                )
              }
              return (
                <button
                  key={tool.key}
                  type="button"
                  onClick={tool.onClick}
                  disabled={tool.disabled}
                  aria-pressed={tool.pressed}
                  aria-haspopup={tool.dialog ? "dialog" : undefined}
                  title={tool.label}
                  className={toolClass}
                >
                  {toolBody}
                </button>
              )
            })}
          </div>
          <p
            data-review-surface="workflow-intent"
            className="hidden min-w-0 items-center gap-2 text-[13px] xl:flex"
            title={workflowPurpose || undefined}
          >
            <span className="shrink-0 text-muted-foreground">Goal</span>
            <span className="min-w-0 max-w-[420px] truncate text-foreground">
              {workflowPurpose || "Add a description in settings."}
            </span>
          </p>
        </div>

        {/* Main content */}
        <div className="flex flex-1 min-h-0 flex-col lg:flex-row lg:bg-[color:var(--g-chrome)]">
          <BuilderCanvasRail
            onAddStep={(tab?: CanvasLibraryTab) => {
              if (tab) setActiveLibrary(tab)
              openLibraryPanel()
            }}
            onFitView={fitCanvasToNodes}
            onShowOverview={() => {
              if (inspectorOpen && inspectorMode === "configure" && !selectedNodeId) closeInspector()
              else {
                setSelectedNodeId(null)
                changeInspectorMode("configure")
              }
            }}
            overviewOpen={inspectorOpen && inspectorMode === "configure" && !selectedNodeId}
            traceOverlay={traceOverlay}
            onToggleTraceOverlay={() => setTraceOverlay((on) => !on)}
            mesonOpen={mesonPanelOpen}
            onToggleMeson={toggleMesonPanel}
          />
          {/* Left library panel - conditionally shown */}
          {libraryPanelOpen && (
          <div
            data-builder-library=""
            className="w-full lg:w-64 border-b lg:border-b-0 lg:border-r border-border bg-card flex flex-col max-h-[40vh] lg:max-h-none overflow-hidden relative animate-in slide-in-from-left-2 duration-200"
            onMouseEnter={resetPanelTimer}
            onClick={resetPanelTimer}
          >
            {/* Library tabs, named as in the menu beside them */}
            <div className="flex border-b border-border">
              {LIBRARY_TABS.map((tab) => (
                <button
                  key={tab.key}
                  onClick={() => setActiveLibrary(tab.key)}
                  aria-pressed={activeLibrary === tab.key}
                  title={tab.title}
                  className={`min-w-0 flex-1 whitespace-nowrap px-1 py-2.5 text-xs font-medium transition-colors ${
                    activeLibrary === tab.key
                      ? "border-b-2 border-foreground text-foreground"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {/* Search */}
            <div className="flex items-center gap-2 p-3 border-b border-border">
              <div className="relative min-w-0 flex-1">
                <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
                <Input
                  placeholder="Search..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="h-8 pl-8 text-xs bg-secondary border-border"
                />
              </div>
              <button
                onClick={closeLibraryPanel}
                aria-label="Close step library"
                className="shrink-0 rounded-md p-1 text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Library items */}
            <div className="flex-1 overflow-y-auto p-2">
              {activeLibrary === "agents" && (
                <div className="space-y-2">
                  <div className="grid grid-cols-2 gap-1.5 px-0.5">
                    <select
                      value={agentDepartmentFilter}
                      onChange={(e) => setAgentDepartmentFilter(e.target.value)}
                      className="h-7 rounded-md border border-border bg-secondary px-1.5 text-[10px] focus:outline-none focus:ring-1 focus:ring-ring"
                      aria-label="Filter agents by department"
                    >
                      <option value="all">All departments</option>
                      {agentDepartments.map((dept) => (
                        <option key={dept} value={dept}>
                          {dept}
                        </option>
                      ))}
                    </select>
                    <select
                      value={agentRoleFilter}
                      onChange={(e) => setAgentRoleFilter(e.target.value)}
                      className="h-7 rounded-md border border-border bg-secondary px-1.5 text-[10px] focus:outline-none focus:ring-1 focus:ring-ring"
                      aria-label="Filter agents by role"
                    >
                      <option value="all">All roles</option>
                      {agentRoles.map((role) => (
                        <option key={role} value={role}>
                          {role}
                        </option>
                      ))}
                    </select>
                  </div>
                  {orgAgents.length === 0 ? (
                    <p className="px-2 py-3 text-xs text-muted-foreground">
                      You have no agents yet. Create or add one on{" "}
                      <Link href="/agents" className="text-info underline-offset-2 hover:underline">
                        AI Team
                      </Link>
                      , then add them here.
                    </p>
                  ) : filteredOrgAgents.length === 0 ? (
                    <p className="px-2 py-3 text-xs text-muted-foreground">
                      No agents match.
                    </p>
                  ) : (
                    <div className="space-y-0.5">
                      {filteredOrgAgents.map((agent) => (
                        <LibraryItem
                          key={agent.id}
                          name={agentDisplayName(agent.name)}
                          description={agentLibrarySubtitle(agent)}
                          icon={departmentIconFor(agent.department)}
                          nodeType="agent"
                          dragPayload={{ config: agentNodeConfig(agent) }}
                          onAdd={() => addExistingAgentNode(agent)}
                        />
                      ))}
                    </div>
                  )}
                  <LibraryItem
                    name="Agent Council"
                    description="Several agents discuss it, then agree"
                    icon={Users}
                    nodeType="council"
                    onAdd={() => {
                      const defaultAgents = resolveCouncilAgentDefaults(orgAgents, installedAgentIds, 3)
                      const agentIds = defaultAgents.map((a) => a.id)
                      const newNode: WorkflowNode = {
                        id: `node-${Date.now()}`,
                        type: "council",
                        name: "Agent Council",
                        description: "Multi-agent decision making",
                        config: agentIds.length > 0 ? { agentIds, agent_ids: agentIds } : {},
                        position: newStepPosition(),
                        connections: [],
                        councilConfig: {
                          participatingAgents: defaultAgents,
                          debateMode: "consensus",
                          outputOptions: [
                            { id: "approve", label: "Approve" },
                            { id: "reject", label: "Reject" },
                            { id: "escalate", label: "Escalate to human" },
                          ],
                        },
                      }
                      setNodes((prev) => [...prev, newNode])
                      setSelectedNodeId(newNode.id)
                    }}
                  />
                  <button
                    className="w-full flex items-center gap-2 p-2 rounded-md border border-dashed border-border hover:border-muted-foreground transition-colors"
                    onClick={() => addNode("agent", "New Agent", "Bind an org agent in the panel")}
                  >
                    <Plus className="h-3.5 w-3.5 text-muted-foreground" />
                    <span className="text-xs text-muted-foreground">Empty step. Choose the agent later</span>
                  </button>
                  <Link
                    href="/agents/new"
                    className="w-full flex items-center gap-2 p-2 rounded-md border border-dashed border-border hover:border-muted-foreground transition-colors text-xs text-muted-foreground"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    Create agent on AI Team
                  </Link>
                </div>
              )}

              {activeLibrary === "connectors" && (
                <div className="space-y-0.5">
                  {orgConnectors.map((conn) => (
                    <LibraryItem
                      key={conn.id}
                      name={`${conn.name}${isUsableConnectorStatus(conn.status) ? "" : ` (${conn.status})`}`}
                      vendor={conn.vendor}
                      nodeType="connector"
                      dragPayload={{
                        vendor: conn.vendor,
                        config: connectorConfigWithBind({}, { vendor: conn.vendor }),
                      }}
                      onAdd={() =>
                        addNode("connector", conn.name, undefined, {
                          vendor: conn.vendor,
                          config: connectorConfigWithBind({}, { vendor: conn.vendor }),
                        })
                      }
                    />
                  ))}
                  {(actionCatalogData?.vendors ?? [])
                    .filter((v) => !orgConnectors.some((c) => c.vendor === v.vendor))
                    .slice(0, 12)
                    .map((v) => (
                      <LibraryItem
                        key={`catalog-${v.vendor}`}
                        name={`${v.displayName || v.vendor} (not connected)`}
                        vendor={v.vendor}
                        nodeType="connector"
                        dragPayload={{
                          vendor: v.vendor,
                          config: connectorConfigWithBind({}, { vendor: v.vendor }),
                        }}
                        onAdd={() =>
                          addNode("connector", v.displayName || v.vendor, "Connect this vendor to run writes", {
                            vendor: v.vendor,
                            config: connectorConfigWithBind({}, { vendor: v.vendor }),
                          })
                        }
                      />
                    ))}
                </div>
              )}

              {activeLibrary === "sources" && (
                <div className="space-y-0.5">
                  {registeredSources.length === 0 ? (
                    <p className="px-2 py-3 text-xs text-muted-foreground">
                      No registered sources yet. Connect one from Sources, then add it here.
                    </p>
                  ) : (
                    registeredSources.map((src) => (
                      <LibraryItem
                        key={src.id}
                        name={src.name}
                        description={src.type}
                        icon={Database}
                        nodeType="source"
                        onAdd={() =>
                          addSourceNode({
                            id: String(src.id),
                            name: String(src.name),
                            type: String(src.type ?? ""),
                          })
                        }
                      />
                    ))
                  )}
                </div>
              )}

              {activeLibrary === "tools" && (
                <div className="space-y-0.5">
                  {BUILDER_TOOL_PRESETS.map((tool) => (
                    <LibraryItem
                      key={tool.id}
                      name={tool.name}
                      description={tool.description}
                      icon={tool.nodeType === "approval" ? Shield : tool.nodeType === "task" ? FileText : Zap}
                      nodeType={tool.nodeType}
                      dragPayload={tool.config ? { config: tool.config } : undefined}
                      onAdd={() =>
                        addNode(tool.nodeType, tool.name, tool.description, {
                          config: tool.config,
                        })
                      }
                    />
                  ))}
                </div>
              )}

              {activeLibrary === "decisions" && (
                <div className="space-y-0.5">
                  {/* Pre-built decision templates */}
                  <LibraryItem
                    name="Evaluate Lead Quality"
                    description="Score and route leads"
                    icon={Target}
                    nodeType="decision"
                    onAdd={() => {
                      const newNode: WorkflowNode = {
                        id: `node-${Date.now()}`,
                        type: "decision",
                        name: "Evaluate Lead Quality",
                        description: "Determine if lead is high value",
                        config: {},
                        position: newStepPosition(),
                        connections: [],
                        decisionConfig: {
                          objective: "Determine if lead is high value based on engagement and profile",
                          strategy: "ai-assisted",
                          inputSources: ["CRM data", "Engagement metrics"],
                        },
                        outputPaths: [
                          { id: "high", label: "High value", condition: "score > 80" },
                          { id: "medium", label: "Medium value", condition: "score >= 40" },
                          { id: "low", label: "Low value", condition: "score < 40", isDefault: true },
                        ],
                      }
                      setNodes((prev) => [...prev, newNode])
                      setSelectedNodeId(newNode.id)
                    }}
                  />
                  <LibraryItem
                    name="Choose Next Action"
                    description="AI selects best action"
                    icon={GitBranch}
                    nodeType="decision"
                    onAdd={() => {
                      const newNode: WorkflowNode = {
                        id: `node-${Date.now()}`,
                        type: "decision",
                        name: "Choose Next Action",
                        description: "Select the best next step based on context",
                        config: {},
                        position: newStepPosition(),
                        connections: [],
                        decisionConfig: {
                          objective: "Choose the best next action based on available data",
                          strategy: "ai-assisted",
                        },
                        outputPaths: [
                          { id: "action-a", label: "Action A" },
                          { id: "action-b", label: "Action B" },
                          { id: "fallback", label: "Fallback", isDefault: true },
                        ],
                      }
                      setNodes((prev) => [...prev, newNode])
                      setSelectedNodeId(newNode.id)
                    }}
                  />
                  <LibraryItem
                    name="Route Customer Request"
                    description="Direct to right team"
                    icon={GitBranch}
                    nodeType="decision"
                    onAdd={() => {
                      const newNode: WorkflowNode = {
                        id: `node-${Date.now()}`,
                        type: "decision",
                        name: "Route Customer Request",
                        description: "Route to appropriate team based on request type",
                        config: {},
                        position: newStepPosition(),
                        connections: [],
                        decisionConfig: {
                          objective: "Determine the correct team to handle this request",
                          strategy: "hybrid",
                        },
                        outputPaths: [
                          { id: "sales", label: "Sales team" },
                          { id: "support", label: "Support team" },
                          { id: "billing", label: "Billing team" },
                          { id: "other", label: "General", isDefault: true },
                        ],
                      }
                      setNodes((prev) => [...prev, newNode])
                      setSelectedNodeId(newNode.id)
                    }}
                  />
                  <LibraryItem
                    name="Select Best Channel"
                    description="Choose communication channel"
                    icon={Gauge}
                    nodeType="decision"
                    onAdd={() => {
                      const newNode: WorkflowNode = {
                        id: `node-${Date.now()}`,
                        type: "decision",
                        name: "Select Best Channel",
                        description: "Choose optimal outreach channel",
                        config: {},
                        position: newStepPosition(),
                        connections: [],
                        decisionConfig: {
                          objective: "Select the best channel for customer outreach",
                          strategy: "rule-based",
                        },
                        outputPaths: [
                          { id: "email", label: "Email" },
                          { id: "sms", label: "SMS" },
                          { id: "call", label: "Phone call" },
                        ],
                      }
                      setNodes((prev) => [...prev, newNode])
                      setSelectedNodeId(newNode.id)
                    }}
                  />
                  
                  {/* Custom decision node */}
                  <button
                    className="w-full flex items-center gap-2 p-2 mt-2 rounded-md border border-dashed border-[color:var(--g-signal)]/30 hover:border-[color:var(--g-signal)]/50 hover:bg-[color:var(--g-signal-surface)] transition-colors"
                    onClick={() => {
                      const newNode: WorkflowNode = {
                        id: `node-${Date.now()}`,
                        type: "decision",
                        name: "Custom Decision",
                        description: "Configure custom branching logic",
                        config: {},
                        position: newStepPosition(),
                        connections: [],
                        decisionConfig: {
                          strategy: "ai-assisted",
                        },
                        outputPaths: [
                          { id: "path-a", label: "Path A" },
                          { id: "path-b", label: "Path B" },
                        ],
                      }
                      setNodes((prev) => [...prev, newNode])
                      setSelectedNodeId(newNode.id)
                    }}
                  >
                    <GitBranch className="h-3.5 w-3.5 text-[color:var(--g-signal)]" />
                    <span className="text-xs text-[color:var(--g-signal)]">Create custom decision</span>
                  </button>

                  <p className="text-xs text-muted-foreground pt-3 pb-1">
                    Logic nodes
                  </p>
                  <LibraryItem
                    name="IF"
                    description="True/false branch on expression"
                    icon={Split}
                    nodeType="if"
                    onAdd={() => {
                      const newNode: WorkflowNode = {
                        id: `node-${Date.now()}`,
                        type: "if",
                        name: "IF",
                        description: "Branch on a simple expression",
                        config: { expression: "$ready == true" },
                        position: newStepPosition(),
                        connections: [],
                        decisionConfig: {
                          strategy: "rule-based",
                          conditions: "$ready == true",
                        },
                        outputPaths: [
                          { id: "true", label: "True" },
                          { id: "false", label: "False", isDefault: true },
                        ],
                      }
                      setNodes((prev) => [...prev, newNode])
                      setSelectedNodeId(newNode.id)
                    }}
                  />
                  <LibraryItem
                    name="Switch"
                    description="Multi-path route by value"
                    icon={GitBranch}
                    nodeType="switch"
                    onAdd={() => {
                      const newNode: WorkflowNode = {
                        id: `node-${Date.now()}`,
                        type: "switch",
                        name: "Switch",
                        description: "Route by matching expression branches",
                        config: { expression: "$status" },
                        position: newStepPosition(),
                        connections: [],
                        decisionConfig: {
                          strategy: "rule-based",
                          conditions: "$status",
                        },
                        outputPaths: [
                          { id: "a", label: "Case A", condition: "$status == a" },
                          { id: "b", label: "Case B", condition: "$status == b" },
                          { id: "default", label: "Default", isDefault: true },
                        ],
                      }
                      setNodes((prev) => [...prev, newNode])
                      setSelectedNodeId(newNode.id)
                    }}
                  />
                  <LibraryItem
                    name="Merge"
                    description="Join parallel paths"
                    icon={GitMerge}
                    nodeType="merge"
                    onAdd={() =>
                      addNode("merge", "Merge", "Wait for upstream paths then continue")
                    }
                  />
                  <LibraryItem
                    name="Loop"
                    description="Iterate a collection"
                    icon={Repeat}
                    nodeType="loop"
                    onAdd={() =>
                      addNode("loop", "Loop", "Iterate items (max iterations guarded)")
                    }
                  />
                </div>
              )}
            </div>

{/* Quick add */}
  <div className="border-t border-border p-3">
  <p className="text-xs text-muted-foreground mb-2">Quick add</p>
  <div className="grid grid-cols-5 gap-1">
  <button
  onClick={() => addNode("agent", "New Agent")}
  className="flex flex-col items-center gap-1 p-2 rounded-md hover:bg-secondary/50 transition-colors"
  >
  <Bot className="h-4 w-4 text-info" />
  <span className="text-[10px] text-muted-foreground">Agent</span>
  </button>
  <button
  onClick={() => addNode("task", "New Task")}
  className="flex flex-col items-center gap-1 p-2 rounded-md hover:bg-secondary/50 transition-colors"
  >
  <FileText className="h-4 w-4 text-success" />
  <span className="text-[10px] text-muted-foreground">Task</span>
  </button>
  <button
  onClick={() => {
  const newNode: WorkflowNode = {
  id: `node-${Date.now()}`,
  type: "decision",
  name: "New Decision",
  description: "Configure branching logic",
  config: {},
  position: newStepPosition(),
  connections: [],
  decisionConfig: { strategy: "ai-assisted" },
  outputPaths: [
  { id: "path-a", label: "Path A" },
  { id: "path-b", label: "Path B" },
  ],
  }
  setNodes((prev) => [...prev, newNode])
  setSelectedNodeId(newNode.id)
  }}
  className="flex flex-col items-center gap-1 p-2 rounded-md hover:bg-[color:var(--g-signal-surface)] transition-colors"
  >
  <GitBranch className="h-4 w-4 text-[color:var(--g-signal)]" />
  <span className="text-[10px] text-[color:var(--g-signal)]">Decision</span>
  </button>
<button
  onClick={() => {
    try {
      const defaultAgents = resolveCouncilAgentDefaults(orgAgents, installedAgentIds, 3)
      const agentIds = defaultAgents.map((agent) => agent.id)
      const newNode: WorkflowNode = {
        id: `node-${Date.now()}`,
        type: "council",
        name: "Agent Council",
        description: "Multi-agent decision making",
        config: agentIds.length > 0 ? { agentIds, agent_ids: agentIds } : {},
        position: newStepPosition(),
        connections: [],
        councilConfig: {
          participatingAgents: defaultAgents,
          debateMode: "consensus",
          outputOptions: [
            { id: "approve", label: "Approve" },
            { id: "reject", label: "Reject" },
            { id: "escalate", label: "Escalate to human" },
          ],
        },
      }
      setNodes((prev) => [...prev, newNode])
      setSelectedNodeId(newNode.id)
    } catch (err) {
      console.error("[v0] Error creating council node:", err)
    }
  }}
  className="flex flex-col items-center gap-1 p-2 rounded-md hover:bg-secondary/50 transition-colors"
>
  <Users className="h-4 w-4 text-foreground" />
  <span className="text-[10px] text-muted-foreground">Council</span>
</button>
  <button
  onClick={() => addNode("approval", "Gate")}
  className="flex flex-col items-center gap-1 p-2 rounded-md hover:bg-secondary/50 transition-colors"
  >
  <Shield className="h-4 w-4 text-destructive" />
  <span className="text-[10px] text-muted-foreground">Gate</span>
  </button>
  </div>
  </div>
          </div>
          )}

          {/* Canvas: a scroll viewport for the graph; overlays sit outside it so panning doesn't move them */}
          <div className="relative min-h-[50vh] min-w-0 flex-1 lg:min-h-0">
          <div 
            ref={canvasRef}
            data-trace-overlay={traceOverlay ? "on" : "off"}
            className={cn(
              "absolute inset-0 overflow-auto bg-background touch-pan-x touch-pan-y",
              isPanning ? "cursor-grabbing select-none" : "cursor-grab",
              isDraggingConnection && "cursor-crosshair",
              traceOverlay && "ring-1 ring-inset ring-[color:var(--g-signal)]/40",
            )}
            onClick={handleCanvasClick}
            onMouseDown={handleCanvasPanStart}
            onDragOver={(e) => {
              if (e.dataTransfer.types.includes("application/gravitre-node")) {
                e.preventDefault()
                e.dataTransfer.dropEffect = "copy"
              }
            }}
            onDrop={handleCanvasDrop}
            onMouseMove={handleConnectionDragMove}
            onMouseUp={handleConnectionDragEnd}
            onMouseLeave={handleConnectionDragEnd}
            onTouchMove={(e) => {
              // Only handle connection drag, not node drag (that's handled by CanvasNode)
              if (isDraggingConnection && e.touches.length === 1) {
                const point = toCanvasPoint(e.touches[0].clientX, e.touches[0].clientY)
                if (point) setDragMousePosition(point)
              }
            }}
            onTouchEnd={handleConnectionDragEnd}
          >
            {/* Enhanced grid background with subtle gradient */}
            {/* Sized to the graph plus margin so there is room to pan past the outermost steps */}
            <div
              aria-hidden
              className="pointer-events-none absolute left-0 top-0 min-h-full min-w-full bg-[color:var(--g-canvas)]"
              style={{ width: canvasExtent.w, height: canvasExtent.h }}
            >
              <div
                className="absolute inset-0"
                style={{
                  backgroundImage:
                    "radial-gradient(circle, var(--g-border-strong) 1px, transparent 1.2px)",
                  backgroundSize: "20px 20px",
                }}
              />
            </div>

            {/* Connections - render as one SVG for all lines */}
            <svg 
              className="absolute inset-0" 
              style={{ overflow: "visible", width: "100%", height: "100%", zIndex: 5, pointerEvents: "none" }}
            >
              {/* SVG Definitions for gradients and filters */}
              <defs>
                <filter id="glow" x="-50%" y="-50%" width="200%" height="200%">
                  <feGaussianBlur stdDeviation="3" result="coloredBlur"/>
                  <feMerge>
                    <feMergeNode in="coloredBlur"/>
                    <feMergeNode in="SourceGraphic"/>
                  </feMerge>
                </filter>
                <filter id="decisionGlow" x="-50%" y="-50%" width="200%" height="200%">
                  <feGaussianBlur stdDeviation="4" result="coloredBlur"/>
                  <feMerge>
                    <feMergeNode in="coloredBlur"/>
                    <feMergeNode in="SourceGraphic"/>
                  </feMerge>
                </filter>
              </defs>
              
              {connections.map((conn, i) => {
                const fromSize = footprintOf(conn.from)
                const toSize = footprintOf(conn.to)
                
                // Check if this is a decision node connection
                const isDecisionSource = conn.from.type === "decision"
                const isDecisionTarget = conn.to.type === "decision"
                
                const totalPaths = isDecisionSource 
                  ? conn.from.connections.length 
                  : 1
                
                // Check if this path is the "chosen" path based on reasoning
                const chosenPathId = conn.from.decisionConfig?.reasoning?.chosenPath
                const outputPath = conn.from.outputPaths?.find(p => 
                  conn.from.connections[conn.from.outputPaths?.findIndex(op => op.id === p.id) || 0] === conn.to.id
                )
                const isChosenPath = chosenPathId && outputPath?.id === chosenPathId
                const isDimmedPath = isDecisionSource && chosenPathId && !isChosenPath
                
                // Direction from true node centres
                const fromCenter = nodeCenter(conn.from.type, originOf(conn.from), fromSize)
                const toCenter = nodeCenter(conn.to.type, originOf(conn.to), toSize)
                const dx = toCenter.x - fromCenter.x
                const dy = toCenter.y - fromCenter.y
                const isHorizontal = Math.abs(dx) > Math.abs(dy)
                
                // Get state-based coloring
                const fromState = conn.from.state || "idle"
                const isActive = fromState === "running" || fromState === "success" || fromState === "evaluating"
                const isEvaluating = fromState === "evaluating"
                
                // Use decision-specific colors for decision nodes
                let strokeColor: string
                let dotColor: string
                // Solid strokes: bounding-box gradients paint nothing on perfectly straight edges.
                if (isDimmedPath) {
                  strokeColor = "var(--workflow-line-dim)"
                  dotColor = "var(--muted-foreground)"
                } else if (isDecisionSource) {
                  strokeColor = isChosenPath ? "var(--workflow-line-active)" : "var(--workflow-decision-mid)"
                  dotColor = isChosenPath ? "var(--workflow-line-active)" : "var(--primary)"
                } else {
                  strokeColor = isActive ? "var(--workflow-line-active)" : "var(--workflow-line-mid)"
                  dotColor = isActive ? "var(--workflow-line-active)" : "var(--workflow-line-mid)"
                }
                const animationDuration = isActive ? "1.5s" : "3s"
                
                // Edges run handle-centre to handle-centre on the facing sides.
                const fromSide: NodeAnchorSide = isHorizontal ? (dx > 0 ? "right" : "left") : (dy > 0 ? "bottom" : "top")
                const toSide: NodeAnchorSide = isHorizontal ? (dx > 0 ? "left" : "right") : (dy > 0 ? "top" : "bottom")
                const fromPt = nodeAnchor(conn.from.type, originOf(conn.from), fromSize, fromSide)
                const toPt = nodeAnchor(conn.to.type, originOf(conn.to), toSize, toSide)
                const fromX = fromPt.x
                const fromY = fromPt.y
                const toX = toPt.x
                const toY = toPt.y
                let pathD: string
                if (isHorizontal) {
                  const controlOffset = Math.max(Math.abs(toX - fromX) * 0.4, 50)
                  const ctrl1X = dx > 0 ? fromX + controlOffset : fromX - controlOffset
                  const ctrl2X = dx > 0 ? toX - controlOffset : toX + controlOffset
                  pathD = `M ${fromX} ${fromY} C ${ctrl1X} ${fromY}, ${ctrl2X} ${toY}, ${toX} ${toY}`
                } else {
                  const controlOffset = Math.max(Math.abs(toY - fromY) * 0.4, 50)
                  const ctrl1Y = dy > 0 ? fromY + controlOffset : fromY - controlOffset
                  const ctrl2Y = dy > 0 ? toY - controlOffset : toY + controlOffset
                  pathD = `M ${fromX} ${fromY} C ${fromX} ${ctrl1Y}, ${toX} ${ctrl2Y}, ${toX} ${toY}`
                }
                
                // Calculate label position (midpoint of the curve)
                const labelX = (fromX + toX) / 2
                const labelY = (fromY + toY) / 2 - 12
                
                // For decision nodes, show the path label instead of data label
                const decisionPathLabel = isBranchingNode(conn.from)
                  ? conn.from.outputPaths
                      ?.filter((p) => p.targetNodeId === conn.to.id)
                      .map((p) => p.label)
                      .join(" / ")
                  : undefined
                const dataLabel = decisionPathLabel || conn.from.dataLabel
                const edgeText = dataLabel && looksLikeCode(dataLabel) ? plainLabel(dataLabel) : (dataLabel ?? "")
                
                // Handler to disconnect this connection
                const handleDisconnect = () => {
                  setNodes(prev => prev.map(n => 
                    n.id === conn.from.id 
                      ? { ...n, connections: n.connections.filter(c => c !== conn.to.id) }
                      : n
                  ))
                  setSelectedEdge(null)
                  toast.info("Connection removed", {
                    description: `Disconnected ${conn.from.name} from ${conn.to.name}`
                  })
                }
                const isEdgeSelected =
                  selectedEdge?.from === conn.from.id && selectedEdge?.to === conn.to.id

                return (
                  <g
                    key={i}
                    data-edge-selected={isEdgeSelected || undefined}
                    className={cn("connection-group group", isDimmedPath && !isEdgeSelected && "opacity-30")}
                  >
{/* Invisible wider hit area: a click selects the edge, it never deletes. */}
  <path
  d={pathD}
  stroke="transparent"
  strokeWidth="20"
  fill="none"
  style={{ cursor: "pointer", pointerEvents: "all" }}
  // Keyboard-operable (WCAG 2.1.1): the wide transparent band shows as the focus ring.
  role="button"
  tabIndex={0}
  aria-pressed={isEdgeSelected}
  className="focus-visible:outline-none focus-visible:[stroke:var(--ring)] focus-visible:[stroke-opacity:0.35]"
  aria-label={`Select connection ${conn.from.name} to ${conn.to.name}`}
  onClick={(e) => {
    e.stopPropagation()
    setSelectedNodeId(null)
    setSelectedEdge(isEdgeSelected ? null : { from: conn.from.id, to: conn.to.id })
  }}
  onKeyDown={(e) => {
    if (e.key !== "Enter" && e.key !== " ") return
    e.preventDefault()
    e.stopPropagation()
    setSelectedNodeId(null)
    setSelectedEdge(isEdgeSelected ? null : { from: conn.from.id, to: conn.to.id })
  }}
  />
                    {isEdgeSelected ? (
                      <path
                        d={pathD}
                        stroke="var(--primary)"
                        strokeWidth="6"
                        fill="none"
                        opacity="0.35"
                        strokeLinecap="round"
                        pointerEvents="none"
                      />
                    ) : null}
                    {/* Glow only while a real run or chosen decision path is active — idle edges stay still. */}
                    {(isActive || isChosenPath) && !isDimmedPath ? (
                    <path
                      d={pathD}
                      stroke={dotColor}
                      strokeWidth={isDecisionSource && isChosenPath ? "10" : "8"}
                      fill="none"
                      opacity={isChosenPath ? "0.3" : "0.2"}
                      filter={isChosenPath ? "url(#decisionGlow)" : "url(#glow)"}
                    />
                    ) : null}
                    {/* Main line with gradient */}
                    <path
                      d={pathD}
                      stroke={strokeColor}
                      strokeWidth={isDecisionSource ? "2" : "1.5"}
                      className="transition-[stroke-width] duration-150 group-hover:[stroke-width:2.25]"
                    fill="none"
                    opacity={
                      traceOverlay
                        ? "1"
                        : isDimmedPath
                          ? "0.4"
                          : "0.9"
                    }
                      strokeLinecap="round"
                      strokeDasharray={isEvaluating && isDecisionSource ? "8 4" : undefined}
                    >
                      {isEvaluating && isDecisionSource && (
                        <animate
                          attributeName="stroke-dashoffset"
                          from="0"
                          to="24"
                          dur="0.8s"
                          repeatCount="indefinite"
                        />
                      )}
                    </path>
                    {/* Execution overlay only on a live run — not idle chrome. */}
                    {isActive && !isDimmedPath && (
                      <>
                        <circle r={isChosenPath ? "5" : "4"} fill={dotColor} filter={isDecisionSource ? "url(#decisionGlow)" : "url(#glow)"}>
                          <animateMotion dur={animationDuration} repeatCount="indefinite" path={pathD} />
                        </circle>
                        <circle r="2.5" fill={dotColor} opacity="0.6">
                          <animateMotion dur={animationDuration} repeatCount="indefinite" path={pathD} begin="0.5s" />
                        </circle>
                        <circle r="2" fill={dotColor} opacity="0.4">
                          <animateMotion dur={animationDuration} repeatCount="indefinite" path={pathD} begin="1s" />
                        </circle>
                      </>
                    )}
                    {/* Endpoints sit on the handle centres */}
                    <circle cx={fromX} cy={fromY} r="3" fill={dotColor} opacity={isDimmedPath ? "0.4" : "1"} />
                    <circle cx={toX} cy={toY} r="3" fill={dotColor} opacity={isDimmedPath ? "0.4" : "1"} />
                    
{/* Disconnect affordance: only exists once the edge is selected, so removal is always a second step. */}
  {isEdgeSelected ? (
  <g 
    className="disconnect-btn"
    role="button"
    aria-label={`Disconnect ${conn.from.name} from ${conn.to.name}`}
    style={{ pointerEvents: "all", cursor: "pointer" }}
    onClick={(e) => {
      e.stopPropagation()
      e.preventDefault()
      handleDisconnect()
    }}
  >
    <title>{`Disconnect ${conn.from.name} from ${conn.to.name}`}</title>
    <circle
      cx={labelX}
      cy={labelY}
      r="9"
      fill="var(--g-frame)"
      stroke="var(--g-frame-rule)"
      strokeWidth="1"
    />
    <line 
      x1={labelX - 3} 
      y1={labelY - 3} 
      x2={labelX + 3} 
      y2={labelY + 3} 
      stroke="var(--g-bone)" 
      strokeWidth="1.75" 
      strokeLinecap="round" 
    />
    <line 
      x1={labelX + 3} 
      y1={labelY - 3} 
      x2={labelX - 3} 
      y2={labelY + 3} 
      stroke="var(--g-bone)" 
      strokeWidth="1.75" 
      strokeLinecap="round" 
    />
  </g>
  ) : null}

  {/* Data label on connection - shown below disconnect button on hover */}
  {dataLabel && (
  <g className={cn("data-label transition-opacity duration-200", isEdgeSelected ? "opacity-100" : "opacity-0 group-hover:opacity-100")}>
  <rect
  x={labelX - Math.max(50, edgeText.length * 3.2 + 10)}
  y={labelY + 18}
  width={Math.max(100, edgeText.length * 6.4 + 20)}
  height={20}
  rx="4"
  fill="var(--g-frame)"
  stroke="var(--g-frame-rule)"
  strokeWidth="1"
  opacity="0.95"
  />
  <text
  x={labelX}
  y={labelY + 32}
  textAnchor="middle"
  fill="var(--g-bone)"
  fontSize="10"
  fontFamily="ui-monospace, monospace"
  fontWeight="500"
  >
  {edgeText}
  </text>
  </g>
  )}
                  </g>
                )
              })}
            </svg>

{/* Start / End markers read from the graph shape */}
  {nodes.map((node) => {
    const isEntry = graphEnds.entryIds.has(node.id)
    const isTerminal = graphEnds.terminalIds.has(node.id)
    if (!isEntry && !isTerminal) return null
    return (
      <span
        key={`graph-end-${node.id}`}
        data-graph-end={isEntry && isTerminal ? "start-end" : isEntry ? "start" : "end"}
        className="pointer-events-none absolute z-0 inline-flex items-center gap-1.5 font-mono text-[11px] font-medium text-muted-foreground"
        style={{ left: node.position.x, top: node.position.y - 26 }}
      >
        <span aria-hidden className="h-px w-3 bg-[color:var(--g-border-strong)]" />
        {isEntry && isTerminal ? "Start · End" : isEntry ? "Start" : "End"}
      </span>
    )
  })}

{/* Nodes */}
  {nodes.map((node) => (
  node.type === "decision" ? (
  <DecisionNode
  key={node.id}
  node={node}
  isSelected={selectedNodeId === node.id}
  isConnectTarget={isDraggingConnection && dragSourceNodeId !== node.id}
  onSelect={() => handleNodeClick(node.id)}
  onDelete={() => handleDeleteNode(node.id)}
  onDrag={(position) => handleDragNode(node.id, position)}
  onShowDetails={() => handleShowDetails(node.id)}
  onConnectionDragStart={handleConnectionDragStart}
  onConnectionDrop={handleConnectionDrop}
  isDraggingConnection={isDraggingConnection}
  connectState={connectStateFor(node.id)}
  />
  ) : node.type === "council" ? (
  <AgentCouncilNode
  key={node.id}
  node={node}
  isSelected={selectedNodeId === node.id}
  isConnectTarget={isDraggingConnection && dragSourceNodeId !== node.id}
  onSelect={() => handleNodeClick(node.id)}
  onDelete={() => handleDeleteNode(node.id)}
  onDrag={(position) => handleDragNode(node.id, position)}
  onShowDetails={() => {
    // For council nodes, show both config panel AND debate view button
    handleShowDetails(node.id)
  }}
  onViewDebate={() => {
    setDebateNodeId(node.id)
    setDebateDialogOpen(true)
  }}
  onConnectionDragStart={handleConnectionDragStart}
  onConnectionDrop={handleConnectionDrop}
  isDraggingConnection={isDraggingConnection}
  connectState={connectStateFor(node.id)}
  />
  ) : (
  <CanvasNode
      key={node.id}
      node={node}
      isSelected={selectedNodeId === node.id}
      isConnectTarget={isDraggingConnection && dragSourceNodeId !== node.id}
      onSelect={() => handleNodeClick(node.id)}
      onDelete={() => handleDeleteNode(node.id)}
      onDrag={(position) => handleDragNode(node.id, position)}
      onShowDetails={() => handleShowDetails(node.id)}
      onConnectionDragStart={handleConnectionDragStart}
      onConnectionDrop={handleConnectionDrop}
      isDraggingConnection={isDraggingConnection}
      connectState={connectStateFor(node.id)}
      isMobile={isMobile}
      reliabilityMessage={
        reliabilityByLabel.get(node.name.toLowerCase())
        || reliabilityByLabel.get((node.selectedAction || "").toLowerCase())
        || null
      }
    />
  )
  ))}

{/* Drag-to-connect line visual */}
  {isDraggingConnection && dragSourceNodeId && dragMousePosition && (() => {
    const sourceNode = nodes.find(n => n.id === dragSourceNodeId)
    if (!sourceNode) return null
    const { x: startX, y: startY } = nodeCenter(sourceNode.type, originOf(sourceNode), footprintOf(sourceNode))
    return (
      <svg 
        className="absolute inset-0 pointer-events-none" 
        style={{ overflow: "visible", width: "100%", height: "100%", zIndex: 100 }}
      >
        {/* Flat dashed preview: no glow, no motion */}
        <line
          x1={startX}
          y1={startY}
          x2={dragMousePosition.x}
          y2={dragMousePosition.y}
          stroke="var(--signal-500)"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeDasharray="6 4"
        />
        <circle cx={startX} cy={startY} r="3" fill="var(--signal-500)" />
        <circle cx={dragMousePosition.x} cy={dragMousePosition.y} r="3" fill="var(--signal-500)" />
      </svg>
    )
  })()}

          </div>
            {traceOverlay ? (
              <div className="pointer-events-none absolute right-4 top-4 z-20 max-w-sm border border-[color:var(--g-border-active)] bg-[color:var(--g-surface-active)] px-3 py-2 text-xs text-foreground">
                <p className="text-xs font-medium text-muted-foreground">Path</p>
                <p className="mt-1">
                  Step times appear after a run.
                </p>
              </div>
            ) : null}
            {/* Empty state CTA */}
            {nodes.length === 0 && !isLoadingGraph && (
              <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center">
                <div className="pointer-events-auto flex flex-col items-center gap-4 text-center max-w-md px-4">
                  <Illustration name="moment-welcome" width={180} />
                  <div>
                    <h3 className="text-lg font-semibold text-foreground">Start building your workflow</h3>
                    <p className="text-sm text-muted-foreground mt-1">
                      Add your first step from the library to begin automating tasks
                    </p>
                  </div>
                  <Button onClick={openLibraryPanel} size="lg" className="gap-2">
                    <Plus className="h-4 w-4" />
                    Add first step
                  </Button>
                </div>
              </div>
            )}

  {/* Drag-to-connect indicator */}
  {isDraggingConnection && (
  <div className="absolute top-4 left-1/2 -translate-x-1/2 flex items-center gap-2 bg-success/10 border border-success/30 text-success rounded-full px-4 py-2 shadow-md z-50">
  <div className="h-2 w-2 rounded-full bg-success animate-pulse" />
  <span className="text-sm font-medium">Drop on a step to connect</span>
  </div>
  )}

            {/* Execution HUD - floating overlay */}
            {(isExecuting || executionStatus !== "idle") && (
              <div className="absolute top-4 left-1/2 -translate-x-1/2 z-50">
                <div className={cn(
                  "flex items-center gap-4 rounded-[6px] border border-[color:var(--g-border-default)] border-l-2 bg-card px-4 py-2.5",
                  executionStatus === "running" && "border-l-[color:var(--info)]",
                  executionStatus === "completed" && "border-l-[color:var(--g-brand)]",
                  executionStatus === "error" && "border-l-destructive",
                  executionStatus === "paused" && "border-l-[color:var(--g-approval)]",
                  executionStatus === "waiting" && "border-l-[color:var(--g-approval)]",
                  executionStatus === "cancelled" && "border-l-destructive"
                )}>
                  {/* Status indicator */}
                  <div className="flex items-center gap-2">
                    {executionStatus === "running" && (
                      <>
                        <Loader2 className="h-5 w-5 text-[color:var(--info)] animate-spin" />
                        <span className="text-sm font-medium text-[color:var(--info)]">Running workflow...</span>
                      </>
                    )}
                    {executionStatus === "completed" && (
                      <>
                        <CheckCircle className="h-5 w-5 text-success" />
                        <span className="text-sm font-medium text-success">Completed</span>
                      </>
                    )}
                    {executionStatus === "error" && (
                      <>
                        <AlertTriangle className="h-5 w-5 text-destructive" />
                        <span className="text-sm font-medium text-destructive">Failed</span>
                      </>
                    )}
                    {executionStatus === "paused" && (
                      <>
                        <Pause className="h-5 w-5 text-warning" />
                        <span className="text-sm font-medium text-warning">Paused</span>
                      </>
                    )}
                    {executionStatus === "waiting" && (
                      <>
                        <Shield className="h-5 w-5 text-warning" />
                        <span className="text-sm font-medium text-warning">Waiting for approval</span>
                      </>
                    )}
                    {executionStatus === "cancelled" && (
                      <>
                        <XCircle className="h-5 w-5 text-destructive" />
                        <span className="text-sm font-medium text-destructive">Cancelled</span>
                      </>
                    )}
                  </div>
                  
                  <div className="w-px h-6 bg-border" />
                  
                  {/* Progress */}
                  <div className="flex items-center gap-3">
                    <div className="text-sm text-muted-foreground">
                      Step <span className="font-mono text-foreground">{executionStep}</span>
                      <span className="text-muted-foreground/50">/</span>
                      <span className="font-mono">{nodes.length}</span>
                    </div>
                    
                    {/* Progress bar */}
                    <div className="w-24 h-1.5 rounded-full bg-muted overflow-hidden">
                      <div 
                        className={cn(
                          "h-full rounded-full transition-all duration-300",
                          executionStatus === "running" && "bg-info",
                          executionStatus === "completed" && "bg-success",
                          executionStatus === "error" && "bg-destructive",
                          executionStatus === "paused" && "bg-warning",
                          executionStatus === "waiting" && "bg-warning",
                          executionStatus === "cancelled" && "bg-destructive"
                        )}
                        style={{ width: `${(executionStep / nodes.length) * 100}%` }}
                      />
                    </div>
                  </div>
                  
                  <div className="w-px h-6 bg-border" />
                  
                  {/* Time elapsed */}
                  <div className="flex items-center gap-2 text-sm text-muted-foreground">
                    <Clock className="h-3.5 w-3.5" />
                    <span className="font-mono">{executionElapsed}s</span>
                  </div>

                  {executionStatus === "running" && lastRunId && (
                    <>
                      <div className="w-px h-6 bg-border" />
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-7 gap-1 px-2 text-xs"
                        disabled={isInterrupting}
                        onClick={handlePauseRun}
                      >
                        {isInterrupting ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <Pause className="h-3 w-3" />
                        )}
                        Pause
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 gap-1 px-2 text-xs text-destructive hover:text-destructive"
                        disabled={isInterrupting}
                        onClick={handleCancelRun}
                      >
                        <XCircle className="h-3 w-3" />
                        Cancel
                      </Button>
                    </>
                  )}
                  
                  {/* Error message and retry */}
                  {executionError && (
                    <>
                      <div className="w-px h-6 bg-border" />
                      <span className="text-xs text-destructive max-w-[min(420px,40vw)] line-clamp-2" title={executionError}>
                        {executionError}
                      </span>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 px-2 text-xs text-destructive hover:text-destructive"
                        onClick={handleRun}
                      >
                        <RefreshCw className="h-3 w-3 mr-1" />
                        Retry
                      </Button>
                    </>
                  )}
                  
                  {/* View Run link when completed */}
                  {executionStatus === "completed" && lastRunId && (
                    <>
                      <div className="w-px h-6 bg-border" />
                      <Button asChild variant="ghost" size="sm" className="h-7 px-2 text-xs text-success hover:text-success">
                        <Link href={`/runs/${lastRunId}`}>
                          <ExternalLink className="h-3 w-3 mr-1" />
                          View run
                        </Link>
                      </Button>
                    </>
                  )}
                  
                  {/* Close/Reset button */}
                  {executionStatus !== "running" && (
                    <button
                      onClick={handleResetExecution}
                      aria-label="Clear this run"
                      className="ml-2 p-1 rounded-md hover:bg-secondary/50 text-muted-foreground hover:text-foreground transition-colors"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>
            )}

            {/* Canvas toolbar */}
            <div className="absolute bottom-4 left-1/2 flex -translate-x-1/2 items-center gap-1 rounded-[6px] max-md:hidden border border-[color:var(--g-border-default)] bg-card p-1">
              <Button 
                variant="ghost" 
                size="sm" 
                className="h-8 gap-1.5 px-2.5 text-xs"
                onClick={openLibraryPanel}
                title="Add step"
              >
                <Plus className="h-4 w-4" />
                Add step
              </Button>
              <div className="w-px h-5 bg-border" />
              <span className="whitespace-nowrap px-2.5 font-mono text-xs font-medium text-muted-foreground">
                {nodes.length} {nodes.length === 1 ? "step" : "steps"}
              </span>
              <div className="w-px h-5 bg-border" />
              <Button
                variant={traceOverlay ? "secondary" : "ghost"}
                size="sm"
                className="h-8 px-3 gap-1.5 text-xs"
                aria-pressed={traceOverlay}
                onClick={() => setTraceOverlay((on) => !on)}
                title="Show the path on the canvas"
              >
                <Activity className="h-3.5 w-3.5" />
                Trace
              </Button>
            </div>

            {/* Floating add button when library is closed */}
            {!libraryPanelOpen && (
              <Button
                onClick={openLibraryPanel}
                size="sm"
                variant="outline"
                className="absolute top-4 left-4 h-8 w-8 p-0 bg-card max-md:hidden lg:hidden"
                title="Add step"
                aria-label="Add step"
              >
                <Plus className="h-4 w-4" />
              </Button>
            )}

          </div>

          {inspectorOpen ? (
          <BuilderInspector
            mode={inspectorMode}
            onModeChange={changeInspectorMode}
            mesonAttention={mesonAttention}
            traceLive={executionStatus === "running"}
            onClose={closeInspector}
          >
            {inspectorMode === "configure" ? (
              selectedNode && !isNarrowViewport ? (
                renderConfigPanel(true)
              ) : (
                <BuilderWorkflowOverview
                  intent={workflowPurpose}
                  entryNodes={graphEnds.entryNodes}
                  terminalNodes={graphEnds.terminalNodes}
                  stepCount={nodes.length}
                  blockingIssues={connectorBlockingIssues.length}
                  onSelectNode={setSelectedNodeId}
                  onAddStep={openLibraryPanel}
                />
              )
            ) : null}
            {inspectorMode === "meson" && !isNarrowViewport ? mesonPanel : null}
            {inspectorMode === "trace" ? (
              <BuilderRunTrace
                status={executionStatus}
                step={executionStep}
                total={nodes.length}
                elapsedSeconds={executionElapsed}
                error={executionError}
                lastRunId={lastRunId}
                traceOverlay={traceOverlay}
                onToggleTraceOverlay={() => setTraceOverlay((on) => !on)}
                onSelectNode={setSelectedNodeId}
                nodes={[...nodes]
                  .sort((x, y) => x.position.x - y.position.x || x.position.y - y.position.y)
                  .map((n) => ({
                    id: n.id,
                    name: n.name,
                    typeLabel: getNodeTypeConfig(n.type).label,
                    state: n.state,
                    stepError: n.stepError,
                  }))}
              />
            ) : null}
          </BuilderInspector>
          ) : null}

          {/* Below lg the inspector folds into sheets so configuration and Meson stay reachable. */}
          {isNarrowViewport ? renderConfigPanel(false) : null}
          {isNarrowViewport ? (
            <Sheet open={inspectorOpen && inspectorMode === "trace"} onOpenChange={(open) => { if (!open) closeInspector() }}>
              <SheetContent side="bottom" className="flex h-[75vh] flex-col gap-0 overflow-y-auto p-0">
                <SheetHeader className="border-b border-border px-4 py-3">
                  <SheetTitle className="text-[15px]">Run steps</SheetTitle>
                  <SheetDescription className="text-xs">Progress of the latest run.</SheetDescription>
                </SheetHeader>
                <BuilderRunTrace
                  status={executionStatus}
                  step={executionStep}
                  total={nodes.length}
                  elapsedSeconds={executionElapsed}
                  error={executionError}
                  lastRunId={lastRunId}
                  traceOverlay={traceOverlay}
                  onToggleTraceOverlay={() => setTraceOverlay((on) => !on)}
                  onSelectNode={(nodeId) => { setSelectedNodeId(nodeId); changeInspectorMode("configure") }}
                  nodes={[...nodes]
                    .sort((x, y) => x.position.x - y.position.x || x.position.y - y.position.y)
                    .map((n) => ({ id: n.id, name: n.name, typeLabel: getNodeTypeConfig(n.type).label, state: n.state, stepError: n.stepError }))}
                />
              </SheetContent>
            </Sheet>
          ) : null}
          {isNarrowViewport ? (
            <Sheet open={mesonPanelOpen} onOpenChange={(open) => { if (!open) closeInspector() }}>
              <SheetContent side="bottom" className="flex h-[75vh] flex-col gap-0 p-0">
                <SheetHeader className="border-b border-border px-4 py-3">
                  <SheetTitle className="text-[15px]">Meson</SheetTitle>
                  <SheetDescription className="text-xs">Suggestions and edits for this workflow.</SheetDescription>
                </SheetHeader>
                {mesonPanel}
              </SheetContent>
            </Sheet>
          ) : null}

          {/* Debate View Dialog */}
          <DebateViewDialog
            open={debateDialogOpen}
            onOpenChange={setDebateDialogOpen}
            node={debateNode}
            onAcceptDecision={() => {
              setDebateDialogOpen(false)
              toast.message("Recommendation reviewed", {
                description: "Nothing has changed. Run the workflow to act on it.",
              })
            }}
            onOverrideDecision={() => {
              toast.info("Override requested", {
                description: "Please select a different action"
              })
            }}
            onRequestMoreEvidence={() => {
              if (lastRunId) router.push(`/runs/${lastRunId}`)
              else toast.message("No runs yet", { description: "Run the workflow to see what happens." })
            }}
          />
        </div>

      {/* Connect/Disconnect Confirmation Dialog */}
      <AlertDialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {dialogType === "connect" ? "Connect these steps?" : "Disconnect these steps?"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {dialogType === "connect"
                ? "The first step passes its results to the second."
                : "The second step will no longer follow the first."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel onClick={handleDialogCancel}>No</AlertDialogCancel>
            <AlertDialogAction onClick={handleDialogConfirm}>Yes</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Settings Dialog */}
      <Dialog open={settingsOpen} onOpenChange={setSettingsOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Workflow settings</DialogTitle>
            <DialogDescription>
              Configure settings for this workflow.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-6 py-4">
            {/* Workflow Name */}
            <div className="space-y-2">
              <Label htmlFor="workflow-name">Workflow name</Label>
              <Input 
                id="workflow-name" 
                value={settingsName}
                onChange={(e) => setSettingsName(e.target.value)}
                placeholder="Enter workflow name"
              />
            </div>

            {/* Description */}
            <div className="space-y-2">
              <Label htmlFor="workflow-description">Description</Label>
              <Textarea 
                id="workflow-description" 
                value={settingsDescription}
                onChange={(e) => setSettingsDescription(e.target.value)}
                placeholder="Enter workflow description"
                rows={3}
              />
            </div>

            {/* Schedule — wired to real workflow_schedules API */}
            <div className="space-y-2 rounded-lg border border-border p-3">
              <Label>Schedule</Label>
              <p className="text-xs text-muted-foreground">
                Run it once or on repeat.
              </p>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  size="sm"
                  className="gap-2"
                  disabled={!canPersist}
                  onClick={() => setScheduleEditorOpen(true)}
                >
                  Schedule this workflow
                </Button>
                {canPersist ? (
                  <Button asChild type="button" size="sm" variant="outline" className="gap-2">
                    <Link href={`/workflows/${id}/schedules`}>Open schedules</Link>
                  </Button>
                ) : null}
              </div>
            </div>

            <p className="text-sm text-muted-foreground">
              To pause for a person, add an approval step. Your approval policies decide who can approve.
            </p>
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setSettingsOpen(false)}>
              Cancel
            </Button>
            <Button onClick={async () => {
              // Update local workflow meta
              setWorkflowMeta(prev => ({
                ...prev,
                name: settingsName,
                description: settingsDescription,
              }))
              setSettingsOpen(false)
              
              // Auto-save if persistable
              if (canPersist) {
                try {
                  await saveBuilderGraph(id, nodes, {
                    name: settingsName,
                    description: settingsDescription,
                  })
                  setLastSavedAt(new Date())
                  toast.success("Settings saved")
                } catch (err) {
                  toast.error("Failed to save settings")
                }
              } else {
                toast.success("Settings changed. Save the workflow to keep them.")
              }
            }}>
              Save settings
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <ScheduleEditorDialog
        open={scheduleEditorOpen}
        onOpenChange={setScheduleEditorOpen}
        workflows={[{ id, name: workflowMeta.name || "This workflow" }]}
        lockedWorkflowId={canPersist ? id : undefined}
        onSaved={() => {
          toast.success("Schedule created", {
            description: "Open Schedules to review upcoming runs.",
            action: canPersist
              ? {
                  label: "View",
                  onClick: () => router.push(`/workflows/${id}/schedules`),
                }
              : undefined,
          })
        }}
      />

      {/* Mobile Node List Sheet */}
      <Sheet open={showMobileNodeList} onOpenChange={setShowMobileNodeList}>
        <SheetContent side="bottom" className="h-[70vh] rounded-t-[10px]">
          <SheetHeader className="pb-4">
            <SheetTitle className="flex items-center justify-between">
              <span>Workflow nodes ({nodes.length})</span>
              <Button
                size="sm"
                onClick={() => {
                  setShowMobileNodeList(false)
                  openLibraryPanel()
                }}
                className="gap-1.5"
              >
                <Plus className="h-4 w-4" />
                Add step
              </Button>
            </SheetTitle>
            <SheetDescription>
              Tap a step to select, swipe left to delete
            </SheetDescription>
          </SheetHeader>
          <div className="flex-1 overflow-auto space-y-2 pb-safe">
            {nodes.map((node, index) => {
              const config = getNodeTypeConfig(node.type)
              const Icon = config.icon
              const stateConfig = nodeStateConfig[node.state || "idle"]
              return (
                <div
                  key={node.id}
                  className={cn(
                    "flex items-center gap-3 p-3 rounded-lg border transition-all active:scale-[0.98]",
                    selectedNodeId === node.id
                      ? "border-info bg-info/10"
                      : "border-border bg-card hover:bg-secondary/50"
                  )}
                  onClick={() => {
                    handleNodeClick(node.id)
                    setShowMobileNodeList(false)
                  }}
                >
                  <div className={cn(
                    "flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border",
                    config.color
                  )}>
                    {node.vendor ? (
                      <ConnectorIcon vendor={node.vendor} size="sm" showStatusIndicator={false} />
                    ) : (
                      <Icon className="h-5 w-5" />
                    )}
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <p className="font-medium text-foreground truncate">{node.name}</p>
                      {node.state && node.state !== "idle" && (
                        <Badge variant="outline" className={cn(
                          "text-[10px] py-0",
                          node.state === "running" && "border-info text-info",
                          node.state === "success" && "border-success text-success",
                          node.state === "error" && "border-destructive text-destructive"
                        )}>
                          {plainLabel(node.state)}
                        </Badge>
                      )}
                    </div>
                    <p className="break-words text-xs text-muted-foreground">{node.description || config.label}</p>
                    {node.connections.length > 0 && (
                      <p className="text-[10px] text-muted-foreground/70 mt-0.5">
                        Leads to {node.connections.length} {node.connections.length === 1 ? "step" : "steps"}
                      </p>
                    )}
                  </div>
                  <div className="flex items-center gap-1">
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`Settings for ${node.name}`}
                      className="h-9 w-9 text-muted-foreground hover:text-foreground"
                      onClick={(e) => {
                        e.stopPropagation()
                        handleShowDetails(node.id)
                        setShowMobileNodeList(false)
                      }}
                    >
                      <Settings className="h-4 w-4" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`Delete ${node.name}`}
                      className="h-9 w-9 text-destructive hover:text-destructive hover:bg-destructive/10"
                      onClick={(e) => {
                        e.stopPropagation()
                        handleDeleteNode(node.id)
                      }}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                </div>
              )
            })}
            {nodes.length === 0 && (
              <div className="flex flex-col items-center justify-center py-12 text-center">
                <Illustration name="moment-welcome" width={140} className="mb-3" />
                <p className="text-muted-foreground">No steps yet</p>
                <Button
                  variant="outline"
                  size="sm"
                  className="mt-3 gap-1.5"
                  onClick={() => {
                    setShowMobileNodeList(false)
                    openLibraryPanel()
                  }}
                >
                  <Plus className="h-4 w-4" />
                  Add first node
                </Button>
              </div>
            )}
          </div>
        </SheetContent>
      </Sheet>

      {/* Mobile Floating Action Bar */}
      {isMobile && (
        <div className="fixed bottom-[calc(env(safe-area-inset-bottom)+16px)] left-4 right-4 z-40 md:hidden" data-gravitre-mobile-action-dock>
          <div className="flex items-center justify-between gap-2 p-2 bg-card border border-border rounded-lg shadow-md">
            <Button
              variant="outline"
              size="sm"
              className="flex-1 h-11 gap-2"
              onClick={() => setShowMobileNodeList(true)}
            >
              <LayoutGrid className="h-4 w-4" />
              <span className="font-medium">{nodes.length} {nodes.length === 1 ? "step" : "steps"}</span>
            </Button>
            <Button
              variant={traceOverlay ? "secondary" : "outline"}
              size="icon"
              className="h-11 w-11 shrink-0"
              aria-pressed={traceOverlay}
              aria-label="Trace"
              onClick={() => setTraceOverlay((on) => !on)}
            >
              <Activity className="h-4 w-4" />
            </Button>
            <Button
              size="sm"
              className="flex-1 h-11 gap-2"
              onClick={openLibraryPanel}
            >
              <Plus className="h-4 w-4" />
              Add step
            </Button>
            {selectedNodeId && (
              <Button
                variant="destructive"
                size="icon"
                aria-label="Delete the selected step"
                className="h-11 w-11 shrink-0"
                onClick={() => handleDeleteNode(selectedNodeId)}
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            )}
          </div>
        </div>
      )}
        </>
        )}
      </div>
      {intelligenceOpen ? (
        <WorkflowIntelligenceDrawer
          key={`intelligence-${intelligenceSession}`}
          open
          onClose={() => setIntelligenceOpen(false)}
          workflowId={id}
          isPersisted={canPersist}
          nodes={nodes.map((n) => ({ id: n.id, name: n.name, type: n.type }))}
          initialTab={intelligenceInitialTab}
          prefetchedDryRun={prefetchedDryRun}
        />
      ) : null}
    </AppShell>
  )
}
