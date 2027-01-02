import { plainLabel } from "./display-names"

/** What Chat says the same way on the website, the desktop and the phone: the steps behind an answer, and the greeting. */

export interface ToolInvocation {
  toolCallId: string
  toolName: string
  state: "call" | "result"
  result?: unknown
  durationMs?: number
}

export type ToolOutcome = "success" | "warning" | "error"

export type ConnectorStatusRow = {
  name?: string
  type?: string
  vendor?: string
  status?: string
  display_status?: string
  execution_available?: boolean
  blocking_reason?: string
  recovery_action?: string
  connected?: boolean
}

export function connectorStatusRows(result: unknown): ConnectorStatusRow[] {
  const data = asRecord(result)
  if (!data || !Array.isArray(data.connectors)) return []
  return data.connectors as ConnectorStatusRow[]
}

export function asRecord(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>
  }
  return null
}

export function getToolOutcome(toolName: string, result: unknown): ToolOutcome {
  const data = asRecord(result)
  if (!data) return "warning"

  const error = typeof data.error === "string" ? data.error.trim() : ""
  if (error) return "error"
  if (data.success === false) return "error"

  if (toolName === "searchKnowledgeBase") {
    const total = typeof data.totalResults === "number" ? data.totalResults : undefined
    const results = Array.isArray(data.results) ? data.results : []
    if ((total ?? results.length) === 0) return "warning"
  }

  if (toolName === "searchWeb") {
    const total = typeof data.totalResults === "number" ? data.totalResults : undefined
    const results = Array.isArray(data.results) ? data.results : []
    const sources = Array.isArray(data.sources) ? data.sources : []
    if ((total ?? results.length ?? sources.length) === 0) return "warning"
  }

  if (toolName === "getConnectorStatus") {
    const connectors = connectorStatusRows(result)
    if (connectors.length === 0) return "warning"
    if (connectors.every((c) => !c.execution_available)) return "warning"
    if (connectors.some((c) => c.blocking_reason === "token_expired")) return "warning"
    return "success"
  }

  return "success"
}

function errorCodeLabel(result: unknown): string | null {
  const data = asRecord(result)
  const code = data?.errorCode ?? data?.error_code
  return typeof code === "string" && code.trim() ? code.trim() : null
}

export function isInternalToolGateResult(result: unknown): boolean {
  const data = asRecord(result)
  if (!data) return false
  const code = String(data.errorCode ?? data.error_code ?? "").trim().toLowerCase()
  if (code === "write_approval_required") return true
  if (Boolean(data.pending_approval)) return true
  const err = String(data.error ?? "").trim().toLowerCase()
  return err.includes("write actions require explicit user approval")
}

function friendlyToolErrorLabel(toolName: string, result: unknown): string {
  const code = (errorCodeLabel(result) || "").toLowerCase()
  if (code === "write_approval_required") return "Waiting for approval"
  if (code === "validation_error") return "Needs a few more details"
  if (code === "capability_ambiguous") return "Need you to pick a system"
  switch (toolName) {
    case "searchWeb":
      return "Web search unavailable"
    case "searchKnowledgeBase":
      return "Knowledge search unavailable"
    default:
      return "That step did not complete"
  }
}

export function getToolLabel(name: string, result: unknown, outcome: ToolOutcome) {
  if (outcome === "error") {
    if (isInternalToolGateResult(result)) return "Preparing approval"
    return friendlyToolErrorLabel(name, result)
  }
  if (outcome === "warning") {
    switch (name) {
      case "searchWeb": return "Web search returned no results"
      case "searchKnowledgeBase": return "Nothing found in your knowledge"
      case "getConnectorStatus": return "No apps connected"
      default: return "No results"
    }
  }
  switch (name) {
    case "searchKnowledgeBase": return "Searched your knowledge"
    case "getAgentStatus": return "Checked agent status"
    case "getConnectorStatus": return "Checked your apps"
    case "getWorkflowRuns": return "Listed workflow runs"
    case "getAnalytics": return "Checked your numbers"
    case "searchWeb": return "Searched the web"
    case "generateDocument": return "Generated document"
    case "runAgentTask": return "Ran agent task"
    case "createWorkflow": return "Created draft workflow"
    default: return plainLabel(name)
  }
}

export function greeting(hour: number): string {
  return hour < 5 || hour >= 18 ? "Good evening" : hour < 12 ? "Good morning" : "Good afternoon"
}

/** A person's first name, only when they gave one. Never a piece of an address. */
export function firstName(displayName: string, email?: string | null): string | null {
  const name = displayName.trim()
  if (!name || name === "You" || name.includes("@") || name === email?.split("@")[0]) return null
  return name.split(/\s+/)[0]
}
