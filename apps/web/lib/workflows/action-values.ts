/**
 * The values a connector step sends: typed on the step (`params`), or taken from an earlier step or
 * from the event that started the run (`param_sources`). One field of a record is named
 * `properties.<field>` or `fields.<field>`, the customer's own fields included.
 */

export type ValueSource = "typed" | "step" | "event" | "item" | "clear" | "template"

export interface ActionValue {
  source: ValueSource
  /** The typed value. */
  value?: unknown
  /** The earlier step, when source is "step". */
  stepId?: string
  /** Names leading to the value, joined by dots. */
  path?: string
}

export interface ActionInput {
  key: string
  label: string
  kind: "text" | "number" | "yesno" | "choice" | "list" | "json"
  required: boolean
  help?: string
  choices?: { value: string; label: string }[]
  /** More than one choice can be picked; the app takes them joined by semicolons. */
  several?: boolean
}

export interface RecordField {
  name: string
  label: string
  type: string
  custom: boolean
  several: boolean
  choices: { value: string; label: string }[]
  fixed_choices: boolean
}

export interface ActionFieldsResponse {
  action: string
  state: "ready" | "not_connected" | "sign_in_again" | "not_allowed" | "busy" | "unavailable"
  /** JSON Schema of what the action takes, or null when there is none. */
  inputs: Record<string, unknown> | null
  holder?: "properties" | "fields"
  fields: RecordField[]
}

type Config = Record<string, unknown>
const isRecord = (v: unknown): v is Record<string, unknown> => Boolean(v) && typeof v === "object" && !Array.isArray(v)
const record = (v: unknown): Record<string, unknown> => (isRecord(v) ? v : {})
const HOLDERS = ["properties", "fields"] as const

/** Actions whose record fields can be read from the connected app. Mirrors RECORD_TYPES in record_fields.py. */
const WITH_RECORD_FIELDS = new Set([
  "hubspot.contacts.create", "hubspot.contacts.update", "hubspot.deals.create", "hubspot.deals.update", "hubspot.tickets.create",
  "salesforce.leads.create", "salesforce.leads.update", "salesforce.accounts.create", "salesforce.accounts.update",
  "salesforce.opportunities.create", "salesforce.opportunities.update",
])
export const hasRecordFields = (action?: string) => WITH_RECORD_FIELDS.has(action ?? "")

function splitKey(key: string): [holder: string, name: string] | null {
  const dot = key.indexOf(".")
  return dot > 0 && (HOLDERS as readonly string[]).includes(key.slice(0, dot)) ? [key.slice(0, dot), key.slice(dot + 1)] : null
}

const plainName = (key: string) => {
  const words = key.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/_/g, " ").toLowerCase().replace(/\bid\b/g, "ID")
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/**
 * What the action takes, from its published description. An action that sets a record's fields takes the record's ID and
 * those fields, which are chosen separately; anything else its description lists isn't sent.
 */
export function actionInputs(action: string | undefined, schema: unknown): ActionInput[] {
  const described = record(record(schema).properties)
  const required = Array.isArray(record(schema).required) ? (record(schema).required as unknown[]) : []
  return Object.entries(described)
    .filter(([key]) => key !== "connector_id" && (!hasRecordFields(action) || key.endsWith("_id")))
    .map(([key, raw]) => {
      const spec = record(raw)
      const types = Array.isArray(spec.type) ? spec.type : [spec.type]
      const choices = Array.isArray(spec.enum) ? spec.enum.filter((v) => typeof v === "string").map((v) => ({ value: v, label: plainName(v) })) : []
      const textList = types.includes("array") && ["string", undefined].includes(record(spec.items).type as string | undefined)
      const kind: ActionInput["kind"] = choices.length ? "choice"
        : types.includes("boolean") ? "yesno"
          : types.includes("string") ? "text"
            : types.includes("integer") || types.includes("number") ? "number"
              : textList ? "list"
                : types.includes("object") || types.includes("array") ? "json" : "text"
      return {
        key, kind, label: plainName(key), required: required.includes(key),
        ...(typeof spec.description === "string" && spec.description ? { help: spec.description } : {}),
        ...(choices.length ? { choices } : {}),
      }
    })
    .sort((a, b) => Number(b.required) - Number(a.required))
}

/** Record fields an action can't go without. */
export const requiredFields = (action?: string): string[] => (action === "hubspot.contacts.create" ? ["email"] : [])

export function recordInput(holder: string, field: RecordField): ActionInput {
  const yesNo = field.type === "bool" || field.type === "boolean"
  return {
    key: `${holder}.${field.name}`, label: field.label, required: false,
    kind: yesNo ? "yesno" : field.fixed_choices && field.choices.length ? "choice" : "text",
    ...(field.choices.length && !yesNo ? { choices: field.choices } : {}),
    ...(field.several ? { several: true } : {}),
  }
}

/** Record fields the step empties. A field left out is left alone, so emptying one is always said outright. */
const cleared = (config: Config | undefined): string[] => {
  const names = record(config?.params).clear_fields
  return Array.isArray(names) ? names.filter((name): name is string => typeof name === "string") : []
}

/** What the step says for one value, or undefined when it says nothing. */
export function readValue(config: Config | undefined, key: string): ActionValue | undefined {
  const sources = record(config?.param_sources)
  if (key in sources) {
    const spec = sources[key]
    if (isRecord(spec) && Array.isArray(spec.from_event)) return { source: "event", path: spec.from_event.join(".") }
    if (isRecord(spec) && Array.isArray(spec.from_item)) return { source: "item", path: spec.from_item.join(".") }
    const step = isRecord(spec) ? spec.from_step ?? spec.fromStep : undefined
    if (isRecord(spec) && typeof step === "string") {
      return { source: "step", stepId: step, path: Array.isArray(spec.path) ? spec.path.join(".") : "" }
    }
    // Anything else was put there by a template or a Play. It's kept as it is.
    return typeof spec === "string" && spec.startsWith("$") ? { source: "template", value: spec } : { source: "typed", value: spec }
  }
  const params = record(config?.params)
  const part = splitKey(key)
  if (part && cleared(config).includes(part[1])) return { source: "clear" }
  const value = part ? record(params[part[0]])[part[1]] : params[key]
  if (value === undefined) return undefined
  return typeof value === "string" && value.startsWith("$") ? { source: "template", value } : { source: "typed", value }
}

/** Values the step already sends that the action's description doesn't name, so nothing it sends stays hidden. */
export function otherInputs(config: Config | undefined, inputs: ActionInput[], holder?: string): ActionInput[] {
  const params = record(config?.params)
  const known = new Set([...inputs.map((input) => input.key), "connector_id", ...(holder ? [holder, "clear_fields"] : [])])
  return [...new Set([...Object.keys(params), ...Object.keys(record(config?.param_sources))])]
    .filter((key) => !known.has(key) && !(holder && key.startsWith(`${holder}.`)))
    .map((key) => {
      const value = readValue(config, key)?.value
      const kind: ActionInput["kind"] = typeof value === "boolean" ? "yesno" : typeof value === "number" ? "number"
        : Array.isArray(value) && value.every((item) => typeof item === "string") ? "list" : value && typeof value === "object" ? "json" : "text"
      return { key, kind, label: plainName(key), required: false }
    })
}

/** The connection this step names, when it names one. */
export function stepConnection(config: Config | undefined): string | undefined {
  const id = record(config?.params).connector_id ?? config?.connector_id
  return typeof id === "string" && /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id) ? id : undefined
}

/** Where this step keeps its record's fields. Salesforce takes either name but reads only `fields` when both are there. */
export function fieldHolder(action: string, config: Config | undefined): "properties" | "fields" {
  const salesforce = action.startsWith("salesforce.")
  return salesforce && (setFields(config, "fields").length || !setFields(config, "properties").length) ? "fields" : "properties"
}

/** The record fields this step sets or empties. */
export const chosenRecordFields = (config: Config | undefined, holder: string): string[] => [...new Set([...setFields(config, holder), ...cleared(config)])]

function setFields(config: Config | undefined, holder: string): string[] {
  const typed = Object.keys(record(record(config?.params)[holder]))
  const taken = Object.keys(record(config?.param_sources)).map(splitKey).filter((part) => part?.[0] === holder).map((part) => part![1])
  return [...new Set([...typed, ...taken])]
}

const without = (from: Record<string, unknown>, key: string) => Object.fromEntries(Object.entries(from).filter(([k]) => k !== key))

/** A new config with one value set, or removed when `next` is undefined. Nothing else on the step changes. */
export function writeValue(config: Config | undefined, key: string, next: ActionValue | undefined): Config {
  const part = splitKey(key)
  let params = record(config?.params)
  let sources = without(record(config?.param_sources), key)
  if (part) {
    const held = without(record(params[part[0]]), part[1])
    params = Object.keys(held).length ? { ...params, [part[0]]: held } : without(params, part[0])
    if ("clear_fields" in params) {
      const left = cleared(config).filter((name) => name !== part[1])
      params = left.length ? { ...params, clear_fields: left } : without(params, "clear_fields")
    }
  } else params = without(params, key)

  if (next?.source === "event" || next?.source === "step" || next?.source === "item") {
    const path = (next.path ?? "").split(".").map((name) => name.trim()).filter(Boolean)
    sources = { ...sources, [key]: next.source === "event" ? { from_event: path } : next.source === "item" ? { from_item: path } : { from_step: next.stepId ?? "", path } }
  } else if (next?.source === "clear") {
    if (part) params = { ...params, clear_fields: [...(Array.isArray(params.clear_fields) ? params.clear_fields : []), part[1]] }
  } else if (next && next.value !== undefined) {
    params = part ? { ...params, [part[0]]: { ...record(params[part[0]]), [part[1]]: next.value } } : { ...params, [key]: next.value }
  }
  const rest = without(without(config ?? {}, "params"), "param_sources")
  return { ...rest, ...(Object.keys(params).length ? { params } : {}), ...(Object.keys(sources).length ? { param_sources: sources } : {}) }
}

/** Another action takes other values, so the old ones aren't carried over. */
export const withoutValues = (config: Config | undefined): Config => without(without(config ?? {}, "params"), "param_sources")

const empty = (value: unknown) =>
  value === undefined || value === null || (typeof value === "string" && !value.trim()) || (Array.isArray(value) && !value.length)

/** True when a value is named but can't give anything yet. */
export function isUnfinished(value: ActionValue | undefined, whole = false): boolean {
  if (!value || ["template", "item", "clear"].includes(value.source)) return false
  if (value.source === "event") return !value.path
  if (value.source === "step") return !value.stepId || !(value.path || whole)
  return empty(value.value)
}

/** Labels of the values that are still missing: required and unset, or started and not finished. */
export function missingValues(config: Config | undefined, inputs: ActionInput[]): string[] {
  return inputs.filter((input) => {
    const value = readValue(config, input.key)
    return value ? isUnfinished(value, input.kind === "json" || input.kind === "list") : input.required
  }).map((input) => input.label)
}

/** Every step that runs before this one, nearest first. */
export function stepsBefore<T extends { id: string; connections: string[] }>(nodes: T[], id: string): T[] {
  const found: T[] = []
  const seen = new Set([id])
  let edge = [id]
  while (edge.length) {
    const before = nodes.filter((n) => !seen.has(n.id) && n.connections.some((to) => edge.includes(to)))
    before.forEach((n) => seen.add(n.id))
    found.push(...before)
    edge = before.map((n) => n.id)
  }
  return found
}
