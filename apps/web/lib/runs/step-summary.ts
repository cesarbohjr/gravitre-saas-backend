import { looksLikeCode, plainLabel } from "@/lib/display-names"
import { withoutIds } from "@/lib/plain-english"

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

const ERROR_TRANSLATIONS: Array<{ pattern: RegExp; message: string; fix?: string }> = [
  {
    pattern: /agent step requires metadata\.agent_id or config\.agent_id/i,
    message: "This step has no agent to run it.",
    fix: "Open the workflow and choose an agent for this step.",
  },
  {
    pattern: /clay\.crm\.sync requires records or record/i,
    message: "HubSpot sync had no contact records to write.",
    fix: "Check that the earlier steps found contacts, then run it again.",
  },
  {
    pattern: /clay\.leads\.push requires records/i,
    message: "Clay push had no contact records to send.",
    fix: "Check that the Apollo search found people, then retry this step.",
  },
  {
    // Core's own sentence, so this page gives the same advice as the Goal page, Chat and Voice.
    pattern: /couldn't use its connection to this app/i,
    message: "Gravitre couldn't use its connection to this app, so this step didn't finish.",
    fix: "Reconnect the app before you run it again.",
  },
  {
    pattern: /connector.*auth|unauthorized|401|403|token.*expired|reconnect/i,
    message: "The app’s sign-in expired, so this step couldn’t finish.",
    fix: "Reconnect the connector, then retry this step.",
  },
  {
    pattern: /timeout|timed out/i,
    message: "The step took too long and was stopped.",
    fix: "Retry it, or give the step more time in the workflow.",
  },
  {
    pattern: /approval.*required|awaiting approval/i,
    message: "This step is waiting for approval.",
    fix: "Open Approvals to decide.",
  },
]

function isUuid(value: string): boolean {
  return UUID_PATTERN.test(value)
}

function humanizeKey(key: string): string {
  return plainLabel(key.replace(/([a-z])([A-Z])/g, "$1_$2").replace(/\s+/g, "_").toLowerCase(), "Value")
}

function formatPrimitive(value: unknown): string | null {
  if (value == null || value === "") return null
  if (typeof value === "boolean") return value ? "Yes" : "No"
  if (typeof value === "number") return String(value)
  if (typeof value === "string") {
    const trimmed = value.trim()
    if (!trimmed) return null
    if (isUuid(trimmed)) return null
    if (trimmed.startsWith("{") || trimmed.startsWith("[")) return null
    if (/^(?=.*[a-f])(?=.*\d)[0-9a-f-]{12,}$/i.test(trimmed)) return null
    return /^[a-z0-9]+(_[a-z0-9]+)+$/.test(trimmed) ? plainLabel(trimmed) : withoutIds(trimmed) || null
  }
  return null
}

/** An app's own message is kept. A bare code, stored data or an id in it is not something to read. */
function errorText(message: string): string {
  if (/^[[{]/.test(message)) return "This step didn’t finish."
  if (!/\s/.test(message)) return looksLikeCode(message) ? plainLabel(message, "This step didn’t finish.") : message
  return withoutIds(message) || "This step didn’t finish."
}

export type StepErrorSummary = {
  title: string
  fix?: string
}

export function summarizeStepError(message: string | null | undefined): StepErrorSummary | null {
  if (!message?.trim()) return null
  const trimmed = message.trim()
  for (const rule of ERROR_TRANSLATIONS) {
    if (rule.pattern.test(trimmed)) {
      return { title: rule.message, fix: rule.fix }
    }
  }
  if (trimmed.startsWith("ERROR:")) {
    return { title: errorText(trimmed.replace(/^ERROR:\s*/i, "")) }
  }
  return { title: errorText(trimmed) }
}

export function summarizeStepPayload(
  value: Record<string, unknown> | null | undefined,
): { summary: string; bullets: string[] } | null {
  if (!value || Object.keys(value).length === 0) return null

  const preferredMessages = ["message", "summary", "result", "output", "description"]
  for (const key of preferredMessages) {
    const text = formatPrimitive(value[key])
    if (text) {
      return { summary: text, bullets: [] }
    }
  }

  const bullets: string[] = []
  for (const [key, raw] of Object.entries(value)) {
    const text = formatPrimitive(raw)
    if (text) bullets.push(`${humanizeKey(key)}: ${text}`)
    else if (raw && typeof raw === "object" && !Array.isArray(raw)) {
      const nested = summarizeStepPayload(raw as Record<string, unknown>)
      if (nested?.summary) bullets.push(`${humanizeKey(key)}: ${nested.summary}`)
    } else if (Array.isArray(raw) && raw.length === 0) {
      bullets.push(`${humanizeKey(key)}: none`)
    }
  }

  if (bullets.length === 0) {
    const keys = Object.keys(value)
    if (keys.length === 1 && Object.keys(value[keys[0]] as object ?? {}).length === 0) {
      return { summary: "Nothing was passed into this step.", bullets: [] }
    }
    return { summary: "Details were saved, but there is nothing to read here.", bullets: [] }
  }

  if (bullets.length === 1) {
    return { summary: bullets[0], bullets: [] }
  }

  return {
    summary: bullets[0],
    bullets: bullets.slice(1, 4),
  }
}

export function humanizeLogLine(line: string): string {
  const trimmed = line.trim()
  if (!trimmed) return trimmed
  const withoutPrefix = trimmed.replace(/^ERROR:\s*/i, "")
  const translated = summarizeStepError(withoutPrefix)
  return translated?.title ?? withoutPrefix
}

export type StepActivityFact = {
  label: string
  value: string
}

export type StepActivitySummary = {
  headline: string
  facts: StepActivityFact[]
  /** Original JSON / text kept for an optional raw toggle. */
  raw: string
  isStructured: boolean
}

function tryParseJsonObject(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>
  }
  if (typeof value !== "string") return null
  const trimmed = value.trim()
  if (!trimmed.startsWith("{") && !trimmed.startsWith("[")) return null
  try {
    const parsed = JSON.parse(trimmed) as unknown
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return parsed as Record<string, unknown>
    }
  } catch {
    return null
  }
  return null
}

function countKeys(value: unknown): number {
  if (!value || typeof value !== "object" || Array.isArray(value)) return 0
  return Object.keys(value as object).length
}

/**
 * Turn engine execution-log JSON into operator-readable Activity facts
 * instead of dumping a dense blob into the run detail panel.
 */
export function summarizeActivityLog(raw: string): StepActivitySummary {
  const parsed = tryParseJsonObject(raw)
  if (!parsed) {
    return {
      headline: humanizeLogLine(raw),
      facts: [],
      raw,
      isStructured: false,
    }
  }

  const facts: StepActivityFact[] = []
  const stepType = formatPrimitive(parsed.step_type) || formatPrimitive(parsed.stepType)
  if (stepType) facts.push({ label: "Kind of step", value: stepKindLabel(stepType) })

  const duration = parsed.duration_ms ?? parsed.durationMs
  if (typeof duration === "number" && Number.isFinite(duration)) {
    facts.push({ label: "Duration", value: duration < 1000 ? "Under a second" : `${(duration / 1000).toFixed(1)} seconds` })
  }
  const attempts = parsed.attempts
  if (typeof attempts === "number" && attempts > 1) {
    facts.push({ label: "Attempts", value: String(attempts) })
  }

  const input = (parsed.input as Record<string, unknown> | undefined) || undefined
  const config =
    (input?.config as Record<string, unknown> | undefined) ||
    (parsed.config as Record<string, unknown> | undefined) ||
    undefined
  const action =
    formatPrimitive(config?.action) ||
    formatPrimitive(config?.tool_action) ||
    formatPrimitive(config?.selectedAction) ||
    formatPrimitive(parsed.action)
  if (action) facts.push({ label: "Action", value: humanizeConnectorAction(action) || action })

  const instruction = formatPrimitive(config?.instruction) || formatPrimitive(config?.task)
  // An instruction written in stored names ("records=$enriched_records") is for the machine, not a reader.
  if (instruction && !/\$\w|\w[._]\w+[._=]\w/.test(instruction)) {
    facts.push({
      label: "Instruction",
      value: instruction.length > 160 ? `${instruction.slice(0, 157)}…` : instruction,
    })
  }

  const upstream = (input?.upstream_outputs as Record<string, unknown> | undefined) || undefined
  const upstreamCount = countKeys(upstream)
  facts.push({
    label: "From earlier steps",
    value: upstreamCount === 0 ? "None" : `${upstreamCount} ${upstreamCount === 1 ? "step" : "steps"}`,
  })

  const paramSources =
    (config?.param_sources as Record<string, unknown> | undefined) ||
    (config?.paramSources as Record<string, unknown> | undefined)
  if (paramSources && countKeys(paramSources) > 0) {
    const bindings = Object.entries(paramSources)
      .slice(0, 4)
      .map(([key, spec]) => {
        if (spec && typeof spec === "object" && !Array.isArray(spec) && "from_step" in spec) {
          return `${humanizeKey(key)}: from an earlier step`
        }
        if (typeof spec === "string" && spec.startsWith("$")) {
          return `${humanizeKey(key)}: set when the run starts`
        }
        const text = formatPrimitive(spec)
        return text ? `${humanizeKey(key)}: ${text}` : humanizeKey(key)
      })
    facts.push({ label: "Values used", value: bindings.join("; ") })
  }

  // Kept as stored so known errors are still recognized; what's shown goes through summarizeStepError.
  const errorMessage = [parsed.error_message, parsed.errorMessage, parsed.error]
    .find((value): value is string => typeof value === "string" && value.trim().length > 0)
  if (errorMessage) {
    const translated = summarizeStepError(errorMessage)
    facts.push({ label: "Error", value: translated?.title || errorMessage })
  }

  const output = parsed.output
  if (output && typeof output === "object" && !Array.isArray(output)) {
    const summarized = summarizeStepPayload(output as Record<string, unknown>)
    if (summarized?.summary) {
      facts.push({ label: "Result", value: summarized.summary })
    }
  } else if (output == null && !errorMessage) {
    facts.push({ label: "Result", value: "Nothing recorded" })
  }

  const headline =
    errorMessage
      ? summarizeStepError(errorMessage)?.title || errorMessage
      : action
        ? `${humanizeConnectorAction(action) || action} ran`
        : stepType
          ? stepKindLabel(stepType)
          : "Step activity"

  return {
    headline,
    facts: facts.slice(0, 8),
    raw,
    isStructured: true,
  }
}

/**
 * API / DB `logs` may be string[], a single JSON string, or a parsed object
 * (execution engine writes one JSON blob). Never assume `.map` works.
 */
export function normalizeStepLogs(logs: unknown): string[] {
  if (logs == null) return []
  if (Array.isArray(logs)) {
    return logs
      .map((item) => {
        if (typeof item === "string") return item
        if (item == null) return ""
        try {
          return typeof item === "object" ? JSON.stringify(item) : String(item)
        } catch {
          return String(item)
        }
      })
      .filter((line) => line.trim().length > 0)
  }
  if (typeof logs === "string") {
    const trimmed = logs.trim()
    return trimmed ? [trimmed] : []
  }
  if (typeof logs === "object") {
    try {
      return [JSON.stringify(logs)]
    } catch {
      return []
    }
  }
  return [String(logs)]
}

/** Prefer structured Activity cards; fall back to plain humanized lines. */
export function summarizeStepActivity(logs: unknown): StepActivitySummary[] {
  return normalizeStepLogs(logs).map((line) => summarizeActivityLog(line))
}

export function humanizeConnectorAction(action: string | undefined): string | null {
  if (!action) return null
  const [vendor, ...rest] = action.split(".")
  if (!vendor || rest.length === 0) return plainLabel(action) || null
  return `${plainLabel(vendor)}: ${plainLabel(rest.join("_")).toLowerCase()}`
}

const STEP_KIND_LABELS: Record<string, string> = {
  approval: "Approval",
  connector: "Changes a connected app",
  invoke_tool: "Uses a connected app",
  agent: "Agent",
  council: "Agents decide together",
  source: "Reads data",
  task: "Task",
  condition: "Decision",
  decision: "Decision",
}

/** What kind of step it is, in words. */
export function stepKindLabel(stepType: string): string {
  return STEP_KIND_LABELS[stepType.toLowerCase()] ?? plainLabel(stepType, "Step")
}
