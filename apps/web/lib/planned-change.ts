/**
 * What a planned write will do, in words: which record, and what it becomes. Read from the run's own
 * definition, so it is what the approver is deciding on. Nothing is guessed: an input an earlier step
 * will supply is named as not known yet.
 */

/** Freshservice's own status numbers. */
export const FRESHSERVICE_STATUSES = [
  { value: 4, label: "Resolved" },
  { value: 5, label: "Closed" },
  { value: 3, label: "Pending" },
  { value: 2, label: "Open" },
] as const

export const TICKET_STATUS_ACTION = "freshservice.tickets.update_status"

export function freshserviceStatusLabel(value: unknown): string | null {
  return FRESHSERVICE_STATUSES.find((s) => s.value === Number(value))?.label ?? null
}

/** "Set Freshservice ticket 4242 to Resolved", or null when either part isn't known. */
export function ticketStatusChange(action: string | null | undefined, ticket: unknown, status: unknown): string | null {
  if (action !== TICKET_STATUS_ACTION) return null
  const label = freshserviceStatusLabel(status)
  return Number.isInteger(ticket) && label ? `Set Freshservice ticket ${ticket} to ${label}` : null
}

export type PlannedWrite = {
  /** The step's own name. */
  name: string
  action: string
  /** Whole change as one sentence, when Gravitre knows how to say it. */
  sentence: string | null
  /** Every value fixed in the plan. */
  inputs: { key: string; value: unknown }[]
  /** Inputs an earlier step of the run will supply. */
  fromSteps: string[]
}

export function plannedWrite(step: {
  text: string; action: string | null; arguments?: Record<string, unknown> | null; inputsFromSteps?: string[]
}): PlannedWrite {
  const args = step.arguments ?? {}
  const fromSteps = step.inputsFromSteps ?? []
  return {
    name: step.text,
    action: step.action ?? "",
    sentence: fromSteps.length ? null : ticketStatusChange(step.action, args.ticket_id, args.status),
    inputs: Object.entries(args).map(([key, value]) => ({ key, value })),
    fromSteps,
  }
}

type DefinitionStep = { name?: string; label?: string; type?: string; node_type?: string; invoke_action?: unknown; config?: Record<string, unknown> | null }
const READ_ACTION = /\.(get|list|search|read|activities|find|query)(_[a-z_]+)?$/
/** Core's step types that change something, or hand the choice to an agent, without naming an action. */
const CHANGING_TYPES = ["email_send", "slack_post_message", "webhook_post"]
const AGENT_TYPES = ["agent", "council"]
const stepType = (step: DefinitionStep) => String(step?.node_type ?? step?.type ?? "").trim().toLowerCase()

function stepAction(step: DefinitionStep): string | null {
  const config = step?.config ?? {}
  const action = step?.invoke_action ?? config.tool_action ?? config.invoke_action ?? config.action ?? config.tool
  return typeof action === "string" && action.includes(".") ? action : null
}

function isWrite(step: DefinitionStep): boolean {
  const action = stepAction(step)
  return CHANGING_TYPES.includes(stepType(step)) || (action !== null && !READ_ACTION.test(action))
}

/**
 * The changes a run was built to make, in words, from its own definition. Null when any of its actions
 * can't be said in full: a sentence that leaves one out would tell the approver less than the truth.
 */
export function runChange(definition: unknown): string | null {
  const def = (definition ?? {}) as {
    _core_objective_binding?: { action?: string; arguments?: Record<string, unknown> }
    steps?: DefinitionStep[]
    nodes?: DefinitionStep[]
  }
  const bound = def._core_objective_binding
  if (bound) return ticketStatusChange(bound.action, bound.arguments?.ticket_id, bound.arguments?.status)
  const changes = new Set<string>()
  for (const step of [...(Array.isArray(def.steps) ? def.steps : []), ...(Array.isArray(def.nodes) ? def.nodes : [])]) {
    if (AGENT_TYPES.includes(stepType(step))) return null
    // A step that names only a capability is given its action when it runs, so what it changes isn't known here.
    if (!stepAction(step) && step?.config?.capability_id) return null
    if (!isWrite(step)) continue
    const config = step?.config ?? {}
    const action = stepAction(step)
    const params = (config.params ?? config.args ?? {}) as Record<string, unknown>
    const sentence = config.param_sources || config.paramSources ? null : ticketStatusChange(action, params.ticket_id, params.status)
    if (!sentence) return null
    changes.add(sentence)
  }
  return changes.size === 1 ? [...changes][0] : null
}

/**
 * Whether every step in the run's plan has a record. Core adds a step's record when it reaches it, so a later
 * step can be missing. False whenever the plan can't be read.
 */
export function everyStepRecorded(definition: unknown, names: string[]): boolean {
  type Steps = { steps?: DefinitionStep[]; nodes?: DefinitionStep[] }
  const def = (definition ?? {}) as Steps & { graph?: Steps }
  const planned = [def.steps, def.graph?.nodes, def.nodes].find((list) => Array.isArray(list) && list.length > 0)
    ?.filter((step) => !["trigger", "start", "end", "note"].includes(stepType(step)))
  if (!planned?.length) return false
  const left = [...names]
  return planned.every((step) => {
    const at = left.indexOf(step.name ?? step.label ?? "")
    if (at === -1) return false
    left.splice(at, 1)
    return true
  })
}

/**
 * Whether the run stopped before the change it was built to make: every step that makes a change is
 * recorded, and none of them ran. False whenever that can't be read from the record.
 */
export function changeNeverStarted(definition: unknown, rows: { name: string; status: string }[]): boolean {
  const steps = (definition as { steps?: DefinitionStep[] } | null)?.steps
  if (!Array.isArray(steps) || !runChange(definition)) return false
  const writes = steps.filter(isWrite)
  return writes.length > 0 && writes.every((step) => {
    const recorded = rows.filter((row) => row.name === step.name)
    return recorded.length > 0 && recorded.every((row) => row.status === "pending" || row.status === "skipped")
  })
}
