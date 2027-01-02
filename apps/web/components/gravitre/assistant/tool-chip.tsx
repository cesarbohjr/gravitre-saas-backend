"use client"

import { useState } from "react"
import Link from "next/link"
import { motion, AnimatePresence } from "framer-motion"
import {
  BarChart3,
  Bot,
  ChevronDown,
  Database,
  FileText,
  Globe,
  Plug,
  Search,
  Workflow,
  Play,
} from "lucide-react"
import { CitationName, citationsOf } from "@/components/gravitre/assistant/assistant-source-links"
import { cn } from "@/lib/utils"
import {
  asRecord,
  connectorStatusRows,
  getToolLabel,
  getToolOutcome,
  isInternalToolGateResult,
  type ConnectorStatusRow,
  type ToolInvocation,
} from "@/lib/chat-steps"
import {
  FileReferenceChipRow,
  hostedFilesFromUnknown,
} from "@/components/gravitre/assistant/file-reference-chip"
import {
  PreviewCodePane,
  previewPropsFromToolResult,
} from "@/components/gravitre/assistant/preview-code-pane"
import { GenericToolChrome } from "@/components/gravitre/agent-ui/generic-tool-chrome"

export { getToolOutcome, isInternalToolGateResult, type ToolInvocation }

const toolIcons: Record<string, typeof Database> = {
  searchKnowledgeBase: Search,
  getAgentStatus: Bot,
  getConnectorStatus: Plug,
  getWorkflowRuns: Workflow,
  getAnalytics: BarChart3,
  searchWeb: Globe,
  generateDocument: FileText,
  runAgentTask: Play,
  createWorkflow: Workflow,
}

function connectorStatusLine(row: ConnectorStatusRow): string {
  const label = row.name || row.type || row.vendor || "Connector"
  if (row.execution_available) return `${label} — connected and executable`
  const reason = String(row.blocking_reason || "").trim()
  if (reason === "token_expired") {
    return `${label} — authentication expired (reconnect required)`
  }
  if (reason === "missing_scope") {
    return `${label} — connected, missing OAuth scopes`
  }
  if (reason === "unsupported_action") {
    return `${label} — connected, action unsupported`
  }
  if (reason === "pending_auth") {
    return `${label} — authentication required`
  }
  const status = row.display_status || row.status || "unknown"
  return `${label} — ${status}`
}

function renderToolDetails(toolName: string, result: unknown) {
  const data = asRecord(result)
  if (!data) return <p className="text-muted-foreground">No results</p>

  const error = typeof data.error === "string" ? data.error.trim() : ""
  const errorCode = typeof data.errorCode === "string" ? data.errorCode.trim() : ""
  if (error || errorCode) {
    if (isInternalToolGateResult(data)) {
      return <p className="text-muted-foreground">Waiting for your approval before running this.</p>
    }
    return (
      <div className="space-y-1 text-destructive">
        {error ? <p>{error}</p> : null}
      </div>
    )
  }

  if (toolName === "searchKnowledgeBase" && Array.isArray(data.results)) {
    if (data.results.length === 0) {
      return (
        <div className="space-y-2 text-[color:var(--status-pending)]">
          <p>No matching documents in your knowledge base.</p>
          <Link href="/connectors" className="text-primary hover:underline text-[11px]">
            Connect sources and enable knowledge sync →
          </Link>
        </div>
      )
    }
    const found = citationsOf([{ toolCallId: "", toolName, state: "result", result }])
    if (!found.length) return <p className="text-muted-foreground">Nothing it found can be opened.</p>
    return (
      <ul className="space-y-1.5">
        {found.map((one, i) => (
          <li key={i} className="text-foreground/90">
            • <CitationName citation={one} />
            {one.background ? null : ` — ${Math.round((one.match || 0) * 100)}% match`}
          </li>
        ))}
      </ul>
    )
  }

  if (toolName === "getConnectorStatus") {
    const connectors = connectorStatusRows(result)
    if (connectors.length === 0) {
      return (
        <div className="space-y-2 text-[color:var(--status-pending)]">
          <p>No apps connected yet.</p>
          <Link href="/connectors" className="text-primary hover:underline text-[11px]">
            Connect CRM, docs, and analytics →
          </Link>
        </div>
      )
    }
    const needsAuth = connectors.some(
      (c) =>
        c.blocking_reason === "pending_auth" ||
        c.blocking_reason === "token_expired" ||
        c.status === "pending_auth" ||
        c.display_status === "disconnected",
    )
    return (
      <div className="space-y-2">
        <ul className="space-y-1">
          {connectors.map((c, i) => (
            <li key={i} className="text-foreground/90">
              • {connectorStatusLine(c)}
            </li>
          ))}
        </ul>
        {needsAuth && (
          <Link href="/connectors" className="text-primary hover:underline text-[11px]">
            Fix authentication on Connectors →
          </Link>
        )}
      </div>
    )
  }

  if (toolName === "getWorkflowRuns" && Array.isArray(data.runs)) {
    return (
      <div className="space-y-2">
        <ul className="space-y-1">
          {(data.runs as { workflowName?: string; name?: string; status?: string }[]).slice(0, 5).map((run, i) => (
            <li key={i} className="text-foreground/90">
              • {run.workflowName || run.name || "Run"} — {run.status === "failed" ? "✗ Failed" : "✓ Success"}
            </li>
          ))}
        </ul>
        <Link href="/workflows" className="text-primary hover:underline text-[11px]">
          View all runs →
        </Link>
      </div>
    )
  }

  if (toolName === "searchWeb") {
    if (error) {
      return <p className="text-destructive">{error}</p>
    }
    if (data.query) {
      const results = Array.isArray(data.results) ? data.results : []
      const sources = Array.isArray(data.sources) ? data.sources : []
      const count = typeof data.totalResults === "number" ? data.totalResults : results.length || sources.length
      if (count === 0) {
        return (
          <div className="space-y-1 text-[color:var(--status-pending)]">
            <p>Query: {String(data.query)}</p>
            <p>No web results returned.</p>
          </div>
        )
      }
      return (
        <div className="space-y-1 text-foreground/90">
          <p>Query: {String(data.query)}</p>
          <p>Sources: {count} results</p>
        </div>
      )
    }
  }

  if (toolName === "generateDocument" && data.title) {
    return (
      <div className="space-y-1 text-foreground/90">
        <p>Generated: {String(data.title)}</p>
        {data.wordCount != null && <p>Format: Markdown, {String(data.wordCount)} words</p>}
        <FileReferenceChipRow files={hostedFilesFromUnknown(data)} className="mt-2" />
        <PreviewCodePane
          {...(previewPropsFromToolResult(data) || {})}
          title={String(data.title)}
          className="mt-2 border-border bg-muted/50"
        />
      </div>
    )
  }

  if (toolName === "getAnalytics" || toolName === "codeTransform") {
    const preview = previewPropsFromToolResult(data)
    const files = hostedFilesFromUnknown(data)
    if (preview || files.length) {
      return (
        <div className="space-y-1 text-foreground/90">
          {toolName === "getAnalytics" ? (
            <p>
              Runs (7d):{" "}
              {String(
                (data.last7Days as { totalRuns?: number } | undefined)?.totalRuns ??
                  "—",
              )}
            </p>
          ) : (
            <p>{String(data.description || data.preview || "Transform complete")}</p>
          )}
          <FileReferenceChipRow files={files} className="mt-2" />
          {preview ? (
            <PreviewCodePane
              {...preview}
              className="mt-2 border-border bg-muted/50"
            />
          ) : null}
        </div>
      )
    }
  }

  return (
    <pre className="text-foreground/90 overflow-x-auto whitespace-pre-wrap font-mono">
      {JSON.stringify(data, null, 2)}
    </pre>
  )
}

export function ToolChip({
  invocation,
  expanded: expandedProp,
  onToggle: onToggleProp,
}: {
  invocation: ToolInvocation
  expanded?: boolean
  onToggle?: () => void
}) {
  const [internalExpanded, setInternalExpanded] = useState(false)
  const expanded = expandedProp ?? internalExpanded
  const onToggle = onToggleProp ?? (() => setInternalExpanded((value) => !value))
  const isComplete = invocation.state === "result"
  if (isComplete && isInternalToolGateResult(invocation.result)) {
    return null
  }
  const outcome = isComplete ? getToolOutcome(invocation.toolName, invocation.result) : "success"
  const Icon = toolIcons[invocation.toolName] || Database
  const duration = invocation.durationMs != null ? ` (${(invocation.durationMs / 1000).toFixed(1)}s)` : ""
  const label = (
    <>
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden />
      <span>{getToolLabel(invocation.toolName, invocation.result, outcome)}{isComplete ? duration : "..."}</span>
    </>
  )

  return (
    <div>
      <div className="gc-step">
        <i data-state={!isComplete ? "run" : outcome === "error" ? "stop" : "done"} aria-hidden />
        {isComplete ? (
          <button
            type="button"
            onClick={onToggle}
            aria-expanded={expanded}
            className="inline-flex items-center gap-2 rounded-md text-left hover:text-[color:var(--gc-ink)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {label}
            <ChevronDown className={cn("h-3 w-3 shrink-0 transition-transform", expanded && "rotate-180")} aria-hidden />
          </button>
        ) : (
          label
        )}
      </div>

      <AnimatePresence>
        {expanded && invocation.result != null && (
          <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }} className="overflow-hidden">
            <GenericToolChrome toolName={invocation.toolName}>
              {renderToolDetails(invocation.toolName, invocation.result)}
            </GenericToolChrome>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

export function extractPendingAuthConnectors(tools: ToolInvocation[]) {
  for (const tool of tools) {
    if (tool.toolName !== "getConnectorStatus" || !tool.result) continue
    const pending = connectorStatusRows(tool.result).filter(
      (c) =>
        c.blocking_reason === "pending_auth" ||
        c.blocking_reason === "token_expired" ||
        c.status === "pending_auth",
    )
    if (pending.length) return pending
  }
  return []
}
