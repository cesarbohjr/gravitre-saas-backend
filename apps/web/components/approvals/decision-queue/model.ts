/**
 * Decision queue view model. Everything here is derived from GET /api/approvals
 * (workflow runs waiting on a human, chat connector writes and browser extension
 * writes). Nothing is invented: a field the backend does not send is left out.
 */

import { looksLikeCode, personName, plainLabel } from "../../../lib/display-names"
import { plannedWrite, type PlannedWrite } from "../../../lib/planned-change"

export type QueueTab = "pending" | "breached" | "approved" | "rejected"
export type ApprovalStatus = "pending" | "approved" | "rejected"
export type RiskLevel = "high" | "medium" | "low"

export type ApprovalPolicy = {
  source: "hitl" | "hitl_default" | "extension_confirm" | "approval_policy"
  id?: string | null
  name?: string | null
  missing?: boolean
  enabled?: boolean
  scope?: string | null
  actionKind?: string | null
  actionKinds?: string[]
  requiredApprovals?: number | null
  approverRoles?: string[]
}

export type ApprovalDecision = {
  approverId?: string | null
  approverName: string | null
  status: string
  comment: string | null
  decidedAt: string | null
}

export type ApprovalStep = {
  text: string
  /** Integration slug (hubspot, slack...) when the step names one. */
  app: string | null
  action: string | null
  access: "read" | "write"
  /** For a write: the values fixed in the plan, and the inputs an earlier step will supply. */
  arguments: Record<string, unknown> | null
  inputsFromSteps: string[]
  /** An agent decides what this step does, so it may change something the plan doesn't name. */
  mayChange?: boolean
}

export type Approval = {
  id: string
  title: string
  description: string
  type: string
  gateType: string
  environment: string
  priority: "high" | "medium" | "low"
  status: ApprovalStatus
  /** Core's answer for the signed-in person. Null when Core didn't say, so nobody is told it's theirs or not. */
  viewerCanApprove: boolean | null
  /** The goal's plan changed after this was asked, so approving can't start it. */
  planChanged: boolean
  requestedBy: string
  requestedById: string | null
  requestedByEmail: string | null
  requestedAt: string | null
  reviewedBy: string | null
  reviewedAt: string | null
  reviewComment: string | null
  slaDeadline: string | null
  slaMinutesRemaining: number | null
  slaMinutes: number | null
  slaBreached: boolean
  requiredApprovals: number | null
  approvalsReceived: number | null
  policy: ApprovalPolicy | null
  decisions: ApprovalDecision[]
  /** What the agent asked to do, one row per planned step (GET /api/approvals `steps`). */
  steps: ApprovalStep[]
  /** Raw request as stored: run parameters for workflow runs, the staged context for writes. */
  rawRequest: Record<string, unknown>
  /** Arguments an approver may edit before approving; null when the request can't be edited. */
  editableParameters: Record<string, unknown> | null
  editBlockedReason: string | null
  editedAt: string | null
  editedBy: string | null
  /** Set while the request is snoozed out of "Pending decisions". */
  snoozedUntil: string | null
  snoozedBy: string | null
  delegatedToId: string | null
  delegatedTo: string | null
  delegatedBy: string | null
  delegatedAt: string | null
  delegateNote: string | null
  context: {
    entity: string
    action: string
    label: string | null
    integration: string | null
    tool: string | null
    args: Record<string, unknown> | null
    impact: string | null
    riskLevel: RiskLevel | null
    /** True when the backend scored risk from the steps instead of a stored score. */
    riskDerived: boolean
    approvalReason: string | null
    conversationId: string | null
    runId: string | null
    /** The Goal this run acts for, when it has one. */
    goalId: string | null
    workflowId: string | null
    pageUrl: string | null
    source: string | null
  }
}

type Raw = Record<string, unknown>

function str(value: unknown): string | null {
  if (value === undefined || value === null) return null
  const out = String(value).trim()
  return out ? out : null
}

function num(value: unknown): number | null {
  if (value === undefined || value === null || value === "") return null
  const n = Number(value)
  return Number.isFinite(n) ? n : null
}

function obj(value: unknown): Raw | null {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Raw) : null
}

function pick(input: Raw, ...keys: string[]): unknown {
  for (const key of keys) {
    if (input[key] !== undefined && input[key] !== null) return input[key]
  }
  return undefined
}

function riskOf(value: unknown): RiskLevel | null {
  const v = str(value)?.toLowerCase()
  if (v === "high" || v === "critical") return "high"
  if (v === "medium" || v === "moderate") return "medium"
  if (v === "low") return "low"
  return null
}

function formatRequester(value: string | null): string {
  if (!value || value === "system") return "Gravitre"
  return personName(value)
}

/** A person's name from a field that may hold an id; null when the field is empty. */
function named(value: unknown): string | null {
  const raw = str(value)
  return raw ? personName(raw) : null
}

/** A title or action someone wrote is kept; a stored key is put into words. */
function words(value: string | null, fallback = ""): string {
  if (!value) return fallback
  return looksLikeCode(value) ? plainLabel(value, fallback) : value
}

function normalizePolicy(raw: unknown): ApprovalPolicy | null {
  const p = obj(raw)
  if (!p) return null
  const source = str(p.source)
  if (
    source !== "hitl" &&
    source !== "hitl_default" &&
    source !== "extension_confirm" &&
    source !== "approval_policy"
  ) {
    return null
  }
  const list = (value: unknown) =>
    Array.isArray(value) ? value.map((v) => String(v)).filter(Boolean) : []
  return {
    source,
    id: str(p.id),
    name: str(p.name),
    missing: Boolean(p.missing),
    enabled: p.enabled === undefined ? undefined : Boolean(p.enabled),
    scope: str(p.scope),
    actionKind: str(pick(p, "action_kind", "actionKind")),
    actionKinds: list(pick(p, "action_kinds", "actionKinds")),
    requiredApprovals: num(pick(p, "required_approvals", "requiredApprovals")),
    approverRoles: list(pick(p, "approver_roles", "approverRoles")),
  }
}

export function normalizeApproval(input: Raw): Approval {
  const ctx = obj(input.context) ?? {}
  const status = str(input.status)
  const priority = str(input.priority)
  const gateType = str(pick(input, "gate_type", "gateType")) ?? str(ctx.gate_type) ?? ""
  const requestRaw = obj(input.request)
  const decisions = Array.isArray(input.decisions)
    ? (input.decisions as unknown[])
        .map((d) => obj(d))
        .filter((d): d is Raw => Boolean(d))
        .map((d) => ({
          approverId: str(pick(d, "approver_id", "approverId")),
          approverName: named(pick(d, "approver_name", "approverName")),
          status: str(d.status) ?? "",
          comment: str(d.comment),
          decidedAt: str(pick(d, "decided_at", "decidedAt")),
        }))
    : []
  const tool = str(pick(ctx, "tool_name", "invoke_action")) ?? null
  return {
    id: String(input.id ?? ""),
    title: words(str(input.title), "Approval request"),
    description: str(input.description) ?? "",
    type: str(input.type) ?? "workflow",
    gateType,
    environment: str(input.environment) ?? "",
    priority: priority === "high" || priority === "low" ? priority : "medium",
    status: status === "approved" || status === "rejected" ? status : "pending",
    planChanged: pick(input, "plan_changed", "planChanged") === true,
    viewerCanApprove: ((v) => (typeof v === "boolean" ? v : null))(pick(input, "viewer_can_approve", "viewerCanApprove")),
    requestedBy: formatRequester(
      str(pick(input, "requestedByName", "requested_by_name", "requestedBy", "requested_by")),
    ),
    requestedById: str(pick(input, "requested_by", "requestedById")),
    requestedByEmail: (() => {
      const raw = str(pick(input, "requestedByEmail", "requested_by_email", "requested_by"))
      return raw && raw.includes("@") ? raw : null
    })(),
    requestedAt: str(pick(input, "requestedAt", "requested_at")),
    reviewedBy: named(pick(input, "reviewedByName", "reviewed_by_name")),
    reviewedAt: str(pick(input, "reviewedAt", "reviewed_at")),
    reviewComment: str(pick(input, "review_comment", "reviewComment")),
    slaDeadline: str(pick(input, "slaDeadline", "sla_deadline")),
    slaMinutesRemaining: num(pick(input, "slaMinutesRemaining", "sla_minutes_remaining")),
    slaMinutes: num(pick(input, "slaMinutes", "sla_minutes")),
    slaBreached: Boolean(pick(input, "slaBreached", "sla_breached")),
    requiredApprovals: num(pick(input, "required_approvals", "requiredApprovals")),
    approvalsReceived: num(pick(input, "approvals_received", "approvalsReceived")),
    policy: normalizePolicy(input.policy),
    decisions,
    steps: Array.isArray(input.steps)
      ? (input.steps as unknown[])
          .map((row) => obj(row))
          .filter((row): row is Raw => Boolean(row))
          .map((row) => ({
            text: words(str(row.text) ?? str(row.action), "Step"),
            app: str(row.app),
            action: str(row.action),
            access: str(row.access) === "write" ? ("write" as const) : ("read" as const),
            arguments: obj(row.arguments),
            inputsFromSteps: Array.isArray(row.inputs_from_steps) ? row.inputs_from_steps.map(String) : [],
            ...(row.may_change === true ? { mayChange: true } : {}),
          }))
      : [],
    rawRequest: requestRaw ?? ctx,
    editableParameters: obj(pick(input, "editable_parameters", "editableParameters")),
    editBlockedReason: str(pick(input, "edit_blocked_reason", "editBlockedReason")),
    editedAt: str(pick(input, "edited_at", "editedAt")),
    editedBy: named(pick(input, "edited_by_name", "editedByName")),
    snoozedUntil: str(pick(input, "snoozed_until", "snoozedUntil")),
    snoozedBy: named(pick(input, "snoozed_by_name", "snoozedByName")),
    delegatedToId: str(pick(input, "delegated_to", "delegatedToId")),
    delegatedTo: named(pick(input, "delegated_to_name", "delegatedToName")),
    delegatedBy: named(pick(input, "delegated_by_name", "delegatedByName")),
    delegatedAt: str(pick(input, "delegated_at", "delegatedAt")),
    delegateNote: str(pick(input, "delegate_note", "delegateNote")),
    context: {
      entity: str(pick(ctx, "workflow_name", "entity")) ?? "",
      action: str(ctx.action) ?? "",
      label: str(ctx.label),
      integration: str(ctx.integration),
      tool,
      // A chat request keeps its values one level down.
      args: obj(ctx.args) ?? obj(obj(ctx.parameters)?.args),
      impact: str(pick(ctx, "impact", "estimated_impact", "estimatedImpact")),
      riskLevel: riskOf(pick(ctx, "risk_level", "riskLevel")),
      riskDerived: Boolean(pick(ctx, "risk_derived", "riskDerived")),
      approvalReason: str(pick(ctx, "approval_reason", "approvalReason")),
      conversationId: str(pick(ctx, "conversation_id", "conversationId")),
      runId: str(pick(ctx, "run_id", "runId")),
      goalId: str(pick(ctx, "goal_id", "goalId")),
      workflowId: str(pick(ctx, "workflow_id", "workflowId")),
      pageUrl: str(pick(ctx, "page_url", "pageUrl")),
      source: str(ctx.source),
    },
  }
}

export function normalizeApprovals(payload: unknown): Approval[] {
  const model = obj(payload)
  if (!model) return []
  const raw =
    (Array.isArray(model.approvals) ? model.approvals : null) ??
    (Array.isArray(model.data) ? model.data : null) ??
    (Array.isArray(model.items) ? model.items : null)
  if (!raw) return []
  return raw
    .map((item) => obj(item))
    .filter((item): item is Raw => Boolean(item))
    .map(normalizeApproval)
    .filter((item) => item.id.length > 0)
}

/* ------------------------------------------------------------------ */
/* Labels                                                              */
/* ------------------------------------------------------------------ */

const WORKFLOW_GATES = new Set(["execute", "chat_orchestration_plan"])
const EXTENSION_GATES = new Set(["browser_extension_write", "browser_extension_workflow"])

export function isWorkflowGate(a: Approval) {
  return WORKFLOW_GATES.has(a.gateType) || (!a.gateType && a.type === "workflow")
}

export function isExtensionGate(a: Approval) {
  return EXTENSION_GATES.has(a.gateType) || a.type.startsWith("extension_")
}

export function typeLabel(a: Approval): string {
  if (a.gateType === "browser_extension_workflow") return "Extension workflow"
  if (isExtensionGate(a)) return "Extension change"
  if (a.gateType === "chat_orchestration_plan") return "Chat plan"
  if (isWorkflowGate(a)) return "Workflow run"
  return "Connector write"
}

export function sourcePhrase(a: Approval): string {
  if (isExtensionGate(a)) return " from the browser extension"
  if (a.gateType === "chat_connector_write" || a.gateType === "chat_orchestration_plan") return " from chat"
  return ""
}

export function environmentLabel(env: string): string | null {
  if (!env) return null
  return env.charAt(0).toUpperCase() + env.slice(1)
}

export function humanize(key: string): string {
  return plainLabel(key.replace(/([a-z])([A-Z])/g, "$1_$2").replace(/\s+/g, "_").toLowerCase(), "Value")
}

/** Impact text is a sentence: keep its words, capitalise only the first letter. */
export function sentenceCase(value: string): string {
  const text = value.trim()
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text
}

export function titleCase(value: string): string {
  return value
    .replace(/[_-]+/g, " ")
    .split(" ")
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ")
}

/* ------------------------------------------------------------------ */
/* Time                                                                */
/* ------------------------------------------------------------------ */

export function parseTime(value: string | null): number | null {
  if (!value) return null
  const t = new Date(value).getTime()
  return Number.isNaN(t) ? null : t
}

export function formatDuration(ms: number): string {
  const mins = Math.max(0, Math.floor(ms / 60000))
  if (mins < 1) return "less than a minute"
  if (mins < 60) return `${mins} min`
  const hours = Math.floor(mins / 60)
  if (hours < 24) return `${hours} h`
  const days = Math.floor(hours / 24)
  return `${days} ${days === 1 ? "day" : "days"}`
}

export function formatDate(value: string | null, now = Date.now()): string | null {
  const t = parseTime(value)
  if (t == null) return null
  const d = new Date(t)
  const sameDay = new Date(now).toDateString() === d.toDateString()
  const thisYear = new Date(now).getFullYear() === d.getFullYear()
  const date = d.toLocaleDateString(undefined, { month: "short", day: "numeric", ...(thisYear ? {} : { year: "numeric" as const }) })
  if (sameDay) {
    return `Today, ${d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`
  }
  return date
}

/** "just now" / "4 minutes ago" / "2 hours ago", then the date. */
export function timeAgo(value: string | null, now = Date.now()): string | null {
  const t = parseTime(value)
  if (t == null) return null
  const mins = Math.floor((now - t) / 60_000)
  if (mins < 1) return "just now"
  if (mins < 60) return `${mins} ${mins === 1 ? "minute" : "minutes"} ago`
  const hours = Math.floor(mins / 60)
  if (hours < 24) return `${hours} ${hours === 1 ? "hour" : "hours"} ago`
  const date = formatDate(value, now)
  return date ? `on ${date}` : null
}

export function isPastSla(a: Approval, now = Date.now()): boolean {
  if (a.status !== "pending") return false
  if (a.slaBreached) return true
  const deadline = parseTime(a.slaDeadline)
  return deadline != null && deadline < now
}

/** "Overdue · waiting 3 days" / "Due in 2 h · waiting 40 min" */
export function slaLine(a: Approval, now = Date.now()): { text: string; breached: boolean } | null {
  if (a.status !== "pending") return null
  const requested = parseTime(a.requestedAt)
  const waiting = requested != null ? `waiting ${formatDuration(now - requested)}` : null
  const deadline = parseTime(a.slaDeadline)
  if (isPastSla(a, now)) {
    return { text: ["Overdue", waiting].filter(Boolean).join(" · "), breached: true }
  }
  if (deadline != null) {
    return { text: [`Due in ${formatDuration(deadline - now)}`, waiting].filter(Boolean).join(" · "), breached: false }
  }
  return waiting ? { text: waiting.charAt(0).toUpperCase() + waiting.slice(1), breached: false } : null
}

/** Under the page title, from the live counts only. The queue is shared, so it never says whose decisions they are. */
export function summarySentence(waiting: number, breached: number): { lead: string; rest: string } {
  if (waiting === 0) return { lead: "Nothing is waiting for approval.", rest: "" }
  const lead = waiting === 1 ? "1 request is waiting" : `${waiting} requests are waiting`
  const late = breached === 0 ? "." : breached === waiting ? (waiting === 1 ? " and overdue." : ", all overdue.") : `, ${breached} overdue.`
  return { lead, rest: `${late} Nothing changes until someone approves.` }
}

/* ------------------------------------------------------------------ */
/* Detail content                                                      */
/* ------------------------------------------------------------------ */

export type DetailRow = { term: string; value: string; mono?: boolean; href?: string }

/**
 * The values this request sends, one per line, exactly as sent. The page says things in words; this is where
 * someone deciding can check the literal record ids and values. Field names are put in words, values never are.
 * Only records Gravitre itself writes are left out. Anything else, known or not, is shown. Null when nothing is sent.
 */
export function exactRequest(a: Approval): string | null {
  const raw = a.rawRequest ?? {}
  const own = Object.entries(raw).filter(([key, value]) => !(isWorkflowGate(a) ? runRecord(key, value, a) : requestRecord(key, value, raw)))
  const sent = own.flatMap(([key, value]) => (!isWorkflowGate(a) && SENT_AS.has(key) && isGroup(value) ? exactFields(value) : exactFields({ [key]: value })))
  const blocks = [sayFields(sent)]
  for (const step of a.steps) {
    const lines = sayFields(exactFields(step.arguments ?? {}))
    if (lines.length) blocks.push([step.text || plainLabel(step.action, "Step"), ...lines])
  }
  const said = blocks.filter((lines) => lines.length).map((lines) => lines.join("\n"))
  return said.length ? said.join("\n\n") : null
}

/** What Core adds to a run's own inputs. A person can name an input almost anything, so only Core's exact names count. */
const RUN_RECORDS = new Set([
  "_graph_execution", "paused_at_node", "approval_context", "approval_scope", "_approver_roles_source", "_approved_measurement_source",
  "_approval_queue_id", "_transparency_log_id", "_core_opportunity_environment", "_core_objective_environment", "_core_objective_binding",
  "_core_ticket_measurement", "_core_ticket_creation", "work_object_id", "work_object_type", "connector_output_refs",
  "requires_outcome_verification", "terminal_outcome_version", "notification_emitted", "outcome_effect", "outcome_uncertain",
  "outcome_verified", "outcome_rollup", "outcome_fanout", "outcome_fanout_version", "outcome_source", "outcome_actor_id",
  "outcome_actor_required", "outcome_stream_published", "outcome_honesty_reason", "outcome_finalized", "outcome_event",
  "outcome_recovery", "outcome_learning",
])
/** Written over a run's inputs only once the run has ended. */
const ENDED_RUN_RECORDS = new Set(["summary", "verification", "verified_output", "step_results"])

function runRecord(key: string, value: unknown, a: Approval): boolean {
  if (key === "play") return isGroup(value) && value.execution_authority === "canonical_workflow_runtime"
  if (key === "source") return value === "canvas" || value === "chat_orchestration"
  if (key === "conversation_id" || key === "requested_by") return a.gateType === "chat_orchestration_plan"
  return RUN_RECORDS.has(key) || (ENDED_RUN_RECORDS.has(key) && a.status !== "pending" && "terminal_outcome_version" in a.rawRequest)
}

/** What Core keeps beside the values of a chat, extension or tool request. The page already says what matters here. */
const REQUEST_RECORDS = new Set([
  "action", "tool", "tool_name", "invoke_action", "label", "entity", "integration", "server_name", "binding", "input_sha256",
  "gate_type", "hitl_action_kind", "hitl_policy_id", "risk_level", "risk_derived", "impact", "estimated_impact", "approval_reason",
  "conversation_id", "workflow_id", "workflow_name", "run_id", "goal_id", "org_id", "user_id", "approval_id", "server_id",
  "mcp_tool_id", "mcp_execution_id", "target_digest", "confirmation_token", "type", "status", "source", "requires_approval",
  "progress_steps", "dialogueMode",
])
const SENT_AS = new Set(["args", "arguments", "params", "parameters", "inputs"])

function requestRecord(key: string, value: unknown, raw: Raw): boolean {
  // The list repeats a tool's parameters as args, and an extension's page address inside its args.
  if (key === "args" && isGroup(raw.parameters)) return JSON.stringify(value) === JSON.stringify(raw.parameters)
  if (key === "page_url" && isGroup(raw.args)) return (raw.args as Raw).page_url === value
  return REQUEST_RECORDS.has(key)
}

const isGroup = (value: unknown): value is Raw => value !== null && typeof value === "object" && !Array.isArray(value)

type ExactField = { label: string; key: string; value: string }

function exactFields(value: unknown, label = "", key = ""): ExactField[] {
  if (value !== null && typeof value === "object" && Object.keys(value).length) {
    return Object.entries(value).flatMap(([name, v]) => {
      const word = Array.isArray(value) ? String(Number(name) + 1) : plainLabel(name.replace(/\s+/g, " ").replace(/([a-z])([A-Z])/g, "$1_$2"), name)
      return exactFields(v, label ? `${label}, ${word}` : word, key ? `${key}.${name}` : name)
    })
  }
  return label ? [{ label, key, value: exactValue(value) }] : []
}

/** The value itself. Text that could pass for another kind of value is quoted, and extra lines are marked as part of it. */
function exactValue(value: unknown): string {
  if (value === null || value === undefined) return "(none)"
  if (typeof value === "object") return "(empty)"
  if (typeof value !== "string") return String(value)
  const lines = value.split(/\r\n|[\n\r\v\f\u0085\u2028\u2029]/)
  if (lines.length > 1) return ["", ...lines].join("\n  > ")
  return value === "" || value !== value.trim() || /^(-?\d+(\.\d+)?|true|false|null|\(none\)|\(empty\)|".*")$/i.test(value) ? JSON.stringify(value) : value
}

/** Two fields that read the same are told apart by their stored names. */
function sayFields(fields: ExactField[]): string[] {
  const seen = new Map<string, number>()
  for (const f of fields) seen.set(f.label, (seen.get(f.label) ?? 0) + 1)
  return fields.map((f) => `${f.label}${seen.get(f.label)! > 1 ? ` (${f.key.replace(/\s+/g, " ")})` : ""}: ${f.value}`)
}

/** A value in words. Nested values are listed by name; an id is said to be one, never printed. */
function displayValue(value: unknown): string | null {
  if (value === null || value === undefined) return null
  if (typeof value === "string") {
    const text = value.trim()
    if (!text) return null
    if (/^(?=.*[a-f])(?=.*\d)[0-9a-f-]{12,}$/i.test(text)) return "One saved record"
    // Web addresses, file names and typed text are what will be sent, so they stay exactly as they are.
    return /^[a-z0-9]+(_[a-z0-9]+)+$/.test(text) ? plainLabel(text) : value
  }
  if (typeof value === "number" || typeof value === "boolean") return value === true ? "Yes" : value === false ? "No" : String(value)
  if (Array.isArray(value)) {
    const all = value.map((v) => displayValue(v)).filter(Boolean)
    const records = all.filter((v) => v === "One saved record").length
    const parts = records > 1 ? [...all.filter((v) => v !== "One saved record"), `${records} saved records`] : all
    return parts.length ? parts.join(", ") : null
  }
  const parts = Object.entries(value as Raw)
    .map(([key, v]) => [humanize(key), displayValue(v)])
    .filter(([, v]) => v)
    .map(([key, v]) => `${key}: ${v}`)
  return parts.length ? parts.join("; ") : null
}

const HIDDEN_ARG_KEYS = new Set(["page_url", "extension_page_url", "org_id", "user_id", "conversation_id"])

/** The writes a waiting run plans to make, from its own definition. */
export function plannedWrites(a: Approval): PlannedWrite[] {
  return isWorkflowGate(a) ? a.steps.filter((s) => s.access === "write").map(plannedWrite) : []
}

/** One line naming the change being decided, or null when the plan doesn't fix it. */
export function changeLine(a: Approval): string | null {
  const writes = plannedWrites(a)
  if (!writes.length || !writes[0].sentence || a.steps.some((s) => s.mayChange)) return null
  return writes.length === 1 ? writes[0].sentence : `${writes[0].sentence}, and ${writes.length - 1} more ${writes.length === 2 ? "change" : "changes"}`
}

/** The server lists at most this many steps of a run. */
const LISTED_STEPS = 20

/** Every part of a value, including the parts being emptied. */
function wholeValue(value: unknown): string {
  if (Array.isArray(value) && value.some((v) => v === null || typeof v === "object")) return value.map(wholeValue).join(", ")
  if (isGroup(value) && Object.keys(value).length) return Object.entries(value).map(([key, v]) => `${humanize(key)}: ${wholeValue(v)}`).join("; ")
  return displayValue(value) ?? "(empty)"
}

/** A value for the summary: a field being emptied is said, and long text is cut with a mark. */
function summaryValue(key: string, value: unknown): string {
  const shown = wholeValue(value)
  return `${humanize(key)}: ${shown.length > 120 ? `${shown.slice(0, 120).trimEnd()}…` : shown}`
}

/**
 * What approving would change, one line per action. Never says less than is known: what the request doesn't
 * state, or only an agent will decide, is said to be so. `partial` means there may be more than is listed.
 */
export function changeSummary(a: Approval): { lines: string[]; note: string | null; partial: boolean } {
  if (a.planChanged) return { lines: [], note: "Nothing. This request is out of date, so approving it can't start it.", partial: false }
  if (a.gateType === "browser_extension_workflow")
    return { lines: [`Runs the workflow ${a.context.entity || "named in this request"}`], note: "This request doesn't list what that workflow changes.", partial: true }
  const mayChange = a.steps.filter((s) => s.mayChange).map((s) => `May change: ${s.text}. The agent decides this while it runs.`)
  if (isWorkflowGate(a)) {
    const writes = plannedWrites(a).map((w) => {
      if (w.sentence) return w.sentence
      const later = w.fromSteps.map(humanize)
      return [w.name, w.inputs.map(({ key, value }) => summaryValue(key, value)).join(" · "), later.length ? `Set by an earlier step while it runs: ${later.join(", ")}` : ""].filter(Boolean).join(". ")
    })
    const lines = [...writes, ...mayChange]
    const cut = a.steps.length >= LISTED_STEPS
    const note = cut
      ? `Only the first ${LISTED_STEPS} steps are listed, so there may be more changes.`
      : lines.length ? null : a.steps.length ? "The listed steps only read. None of them makes a change." : NO_CHANGE_STATED
    return { lines, note, partial: cut }
  }
  const { args, label, action, tool, integration } = a.context
  const values = Object.entries(args ?? {}).filter(([key]) => !HIDDEN_ARG_KEYS.has(key)).map(([key, value]) => summaryValue(key, value)).join(" · ")
  const inApp = (text: string, app: string | null) => (app && !text.toLowerCase().includes(app.toLowerCase()) ? `${text} in ${app}` : text)
  const writes = a.steps.filter((s) => s.access === "write")
  // One request is one action. Its step repeats the label, or the title when there is no label.
  if (writes.length > 1) return { lines: [...writes.map((s) => inApp(s.text, s.app ? plainLabel(s.app) : null)), ...mayChange], note: values || null, partial: false }
  if (a.steps.length && !writes.length && !mayChange.length) return { lines: [], note: "This request is marked as reading only.", partial: false }
  const what = words(label || action || tool || writes[0]?.text || "")
  if (!what) return { lines: mayChange, note: mayChange.length ? null : NO_CHANGE_STATED, partial: false }
  const app = integration === "mcp" ? a.context.entity : integration ?? writes[0]?.app
  return { lines: [[inApp(what, app ? plainLabel(app) : null), values].filter(Boolean).join(". "), ...mayChange], note: null, partial: false }
}

/**
 * What to call reading the rest, when one line can't hold everything this request changes. Null when it can.
 * `cut` is whether the line itself is shortened on screen.
 */
export function reviewLabel(a: Approval, cut: boolean): string | null {
  const { lines, note, partial } = changeSummary(a)
  if (partial || note === NO_CHANGE_STATED) return "Review the full request"
  if (lines.length > 1) return `Review all ${lines.length} changes`
  return cut || lines.some((line) => line.includes("…")) ? "Review the full change" : null
}

/** Changes whenever the request would do something else, so an edited one is read again. */
export const reviewKey = (a: Approval) => JSON.stringify([a.id, a.steps, a.context.args ?? null])

const NO_CHANGE_STATED = "This request doesn't say what it will change."

/** Whose decision this is, in words. Only Core's own answer makes it personal. */
export function whoDecides(a: Approval): string {
  if (a.planChanged) return "Out of date"
  if (a.viewerCanApprove === true) return "You can decide this"
  if (a.viewerCanApprove === false) return "Waiting for someone else to approve"
  return "Decision pending"
}

/** Whether an Approve button would do anything for this person. Core still checks for itself. */
export function approveOffered(a: Approval): boolean {
  return a.viewerCanApprove !== false && !a.planChanged
}

/** Why the signed-in person sees no Approve button. */
export function cannotApproveNote(a: Approval, viewerId: string | null): string {
  if (a.planChanged) return "The goal's plan changed after this was asked, so approving it can't start it. Reject it to clear the way for the new plan."
  if (viewerId && a.decisions.some((d) => d.approverId === viewerId && d.status === "approved"))
    return "You already approved this. Someone else has to approve it too. You can still reject it, and then nothing runs."
  return viewerId && a.requestedById === viewerId
    ? "You asked for this, so someone else has to approve it. You can still reject it, and then nothing runs."
    : "Your role can't approve this one, so someone else has to. You can still reject it, and then nothing runs."
}

export function whatWillHappen(a: Approval): DetailRow[] {
  const rows: DetailRow[] = []
  const ctx = a.context
  const env = environmentLabel(a.environment)
  if (isWorkflowGate(a)) {
    for (const write of plannedWrites(a)) {
      if (write.sentence) rows.push({ term: "Change", value: write.sentence })
      else {
        const shown = write.inputs.map(({ key, value }) => `${humanize(key)}: ${wholeValue(value)}`)
        const later = write.fromSteps.map(humanize)
        rows.push({
          term: "Change",
          value: [write.name, shown.join(" · "), later.length ? `Set by an earlier step while it runs: ${later.join(", ")}` : ""].filter(Boolean).join(". "),
        })
      }
    }
    for (const step of a.steps.filter((s) => s.mayChange))
      rows.push({ term: "May also change", value: `${step.text}. The agent decides this while it runs.` })
    rows.push({ term: "Action", value: a.gateType === "chat_orchestration_plan" ? "Run the chat plan" : "Run the workflow" })
    if (ctx.entity) {
      rows.push({
        term: "Workflow",
        value: ctx.entity,
        href: ctx.workflowId ? `/workflows/${encodeURIComponent(ctx.workflowId)}` : undefined,
      })
    }
    if (env) rows.push({ term: "Environment", value: env })
    if (a.requiredApprovals) {
      const got = a.approvalsReceived ?? 0
      rows.push({
        term: "Approvals needed",
        value: a.requiredApprovals === 1 ? "1" : `${a.requiredApprovals} (${got} received)`,
      })
    }
  } else {
    const action = words(ctx.label || ctx.action || ctx.tool)
    if (action) rows.push({ term: "Action", value: action })
    const app = ctx.integration ? plainLabel(ctx.integration) : ctx.entity
    if (app || env) rows.push({ term: "App", value: [app, env].filter(Boolean).join(" · ") })
    const args = ctx.args ?? {}
    for (const [key, value] of Object.entries(args)) {
      if (HIDDEN_ARG_KEYS.has(key)) continue
      rows.push({ term: humanize(key), value: wholeValue(value) })
    }
    if (ctx.pageUrl) {
      let host = ctx.pageUrl
      try {
        host = new URL(ctx.pageUrl).hostname
      } catch {
        /* not a web address: shown as sent */
      }
      rows.push({ term: "Proposed on", value: host })
    }
  }
  if (ctx.impact) rows.push({ term: "Impact", value: sentenceCase(ctx.impact) })
  if (ctx.runId) rows.push({ term: "Run", value: "Open the run", href: `/runs/${encodeURIComponent(ctx.runId)}` })
  return rows
}

const SCOPE_PHRASE: Record<string, string> = {
  org: "the whole workspace",
  department: "one department",
  user: "one person",
}

function rolesPhrase(roles: string[] | undefined): string | null {
  if (!roles || roles.length === 0) return null
  const named = roles.map((r) => plainLabel(r).toLowerCase())
  if (named.length === 1) return `an ${named[0]}`.replace(/^an ([^aeiou])/, "a $1")
  return `${named.slice(0, -1).join(", ")} or ${named[named.length - 1]}`
}

/** "Admins and owners" */
function approversPhrase(roles: string[]): string {
  const named = roles.map((r) => `${plainLabel(r).toLowerCase()}s`)
  const text = named.length === 1 ? named[0] : `${named.slice(0, -1).join(", ")} and ${named[named.length - 1]}`
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** "write" is Gravitre's word for it; people say "change". */
const kindWord = (kind: string) => (kind === "write" ? "change" : plainLabel(kind).toLowerCase())

export function policyCopy(a: Approval): { title: string; body: string } | null {
  const p = a.policy
  if (!p) return null
  const kind = kindWord(p.actionKind || "write")
  const needs = (n?: number | null) => (n && n > 1 ? `${n} approvals` : "1 approval")
  const roles = rolesPhrase(p.approverRoles)
  if (p.source === "hitl") {
    if (p.missing) {
      return {
        title: "The policy that paused this no longer exists.",
        body: "It was removed after this arrived. This still needs a decision.",
      }
    }
    const kinds = p.actionKinds && p.actionKinds.length ? p.actionKinds.map(kindWord).join(", ") : kind
    return {
      title: `Policy: ${p.name ?? "Approval policy"}.`,
      body: [
        `Covers ${kinds} actions for ${SCOPE_PHRASE[p.scope ?? "org"] ?? "this workspace"}.`,
        `Needs ${needs(p.requiredApprovals)}${roles ? ` from ${roles}` : ""}.`,
        p.enabled === false ? "The policy has since been turned off." : null,
      ]
        .filter(Boolean)
        .join(" "),
    }
  }
  if (p.source === "hitl_default") {
    return {
      title: `No policy covers this ${kind}, so it waits for an admin.`,
      body: "Changes and deletions need approval unless a policy says otherwise.",
    }
  }
  if (p.source === "extension_confirm") {
    return {
      title: "Changes proposed in the browser extension wait for a confirmation.",
      body: "The person who proposed it or an admin can decide. It runs as the person who proposed it.",
    }
  }
  const scopeTitle =
    p.scope === "workflow"
      ? `Policy: this workflow needs ${needs(p.requiredApprovals)} before it runs.`
      : p.scope === "org"
        ? `Policy: workflow runs in this workspace need ${needs(p.requiredApprovals)}.`
        : `Workflow runs need ${needs(p.requiredApprovals)} by default.`
  return {
    title: scopeTitle,
    body: roles ? `${approversPhrase(p.approverRoles!)} can approve.` : "Workspace admins can approve.",
  }
}

export type ActivityEvent = { key: string; title: string; detail: string | null; tone: "muted" | "red" | "amber" | "green" }

export function activity(a: Approval, now = Date.now()): ActivityEvent[] {
  const events: ActivityEvent[] = []
  events.push({
    key: "requested",
    title: `Requested by ${a.requestedBy}${sourcePhrase(a)}`,
    detail: formatDate(a.requestedAt, now),
    tone: "muted",
  })
  const deadline = parseTime(a.slaDeadline)
  const reviewed = parseTime(a.reviewedAt)
  const passedSla =
    deadline != null &&
    deadline < now &&
    (a.status === "pending" || (reviewed != null && reviewed > deadline))
  if (passedSla) {
    events.push({
      key: "sla",
      title: a.status === "pending" ? "Overdue with no decision" : "Decided after it was due",
      detail: a.status === "pending" ? "Listed under Overdue" : formatDate(a.slaDeadline, now),
      tone: "red",
    })
  }
  if (a.decisions.length) {
    for (const [i, d] of a.decisions.entries()) {
      const verb = d.status === "rejected" ? "Rejected" : "Approved"
      events.push({
        key: `decision-${i}`,
        title: `${verb}${d.approverName ? ` by ${d.approverName}` : ""}`,
        detail: [formatDate(d.decidedAt, now), d.comment ? `"${d.comment}"` : null].filter(Boolean).join(" · ") || null,
        tone: d.status === "rejected" ? "red" : "green",
      })
    }
  } else if (a.status !== "pending") {
    events.push({
      key: "decided",
      title: `${a.status === "rejected" ? "Rejected" : "Approved"}${a.reviewedBy ? ` by ${a.reviewedBy}` : ""}`,
      detail: formatDate(a.reviewedAt, now),
      tone: a.status === "rejected" ? "red" : "green",
    })
  }
  if (a.status === "pending") {
    events.push({ key: "waiting", title: "Waiting for a decision", detail: "Now", tone: "amber" })
  }
  return events
}

export function lockNote(a: Approval): string {
  if (isExtensionGate(a)) {
    return "Approving makes this change as the person who proposed it."
  }
  if (a.gateType === "chat_connector_write") {
    return "Approving makes this change now."
  }
  return "Approving lets the run start. Open the run to see whether it finished."
}

export function matchesQuery(a: Approval, query: string): boolean {
  const q = query.trim().toLowerCase()
  if (!q) return true
  return [
    a.title,
    a.description,
    a.requestedBy,
    a.context.entity,
    a.context.action,
    a.context.label,
    a.context.integration,
    a.context.tool,
    typeLabel(a),
  ]
    .filter(Boolean)
    .some((v) => String(v).toLowerCase().includes(q))
}

/** "Member, Jul 18, 2026" / "Dana and Sam, Jul 15, 2026" / "Waiting for a decision". */
export function decidedByLine(a: Approval, now = Date.now()): string {
  if (a.status === "pending") {
    const got = a.approvalsReceived ?? 0
    const need = a.requiredApprovals ?? a.policy?.requiredApprovals ?? null
    return need && need > 1 ? `Waiting for a decision · ${got} of ${need} approvals` : "Waiting for a decision"
  }
  const names = a.decisions.length
    ? [...new Set(a.decisions.filter((d) => d.status === a.status).map((d) => d.approverName).filter(Boolean))]
    : a.reviewedBy
      ? [a.reviewedBy]
      : []
  const who = names.length === 0 ? "Not recorded" : names.length === 1 ? String(names[0]) : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`
  const when = formatDate(a.reviewedAt, now)
  return when ? `${who}, ${when}` : who
}

/** One line naming the rule that made the request wait. */
export function policyLine(a: Approval): string {
  const p = a.policy
  if (!p) return a.context.approvalReason ?? "Not reported"
  const n = p.requiredApprovals && p.requiredApprovals > 1 ? `${p.requiredApprovals} approvals` : "one approval"
  if (p.source === "hitl") return p.missing ? "A policy that no longer exists" : p.name ?? `Approval policy: ${n}`
  if (p.source === "hitl_default") return `Changes need ${n} by default`
  if (p.source === "extension_confirm") return "Extension changes need a confirmation"
  if (a.gateType === "chat_orchestration_plan") return `Chat plans need ${n}`
  if (p.scope === "workflow") return `This workflow needs ${n}`
  if (p.scope === "org") return `Workflow runs need ${n}`
  return `Workflow runs need ${n} by default`
}

export function riskLabel(level: RiskLevel | null): string {
  if (!level) return "Not scored"
  return `${level.charAt(0).toUpperCase()}${level.slice(1)} risk`
}

/** True while a pending request is snoozed out of "Pending decisions". */
export function isSnoozed(a: Approval, now: number): boolean {
  if (a.status !== "pending" || !a.snoozedUntil) return false
  const until = parseTime(a.snoozedUntil)
  return until != null && until > now
}

/** Snooze choices offered in the "..." menu: label and the time it returns. */
export function snoozeOptions(now: number): { label: string; until: string }[] {
  const at = new Date(now)
  const tomorrow = new Date(at)
  tomorrow.setDate(at.getDate() + 1)
  tomorrow.setHours(9, 0, 0, 0)
  const monday = new Date(at)
  monday.setDate(at.getDate() + ((8 - at.getDay()) % 7 || 7))
  monday.setHours(9, 0, 0, 0)
  return [
    { label: "For 1 hour", until: new Date(now + 60 * 60_000).toISOString() },
    { label: "For 4 hours", until: new Date(now + 4 * 60 * 60_000).toISOString() },
    { label: "Until tomorrow, 9 AM", until: tomorrow.toISOString() },
    { label: "Until Monday, 9 AM", until: monday.toISOString() },
  ].filter((o) => Date.parse(o.until) - now <= 7 * 24 * 60 * 60_000)
}
