"use client"

import { useId, useState } from "react"
import useSWR from "swr"
import { Plus, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { fetcher } from "@/lib/fetcher"
import {
  actionInputs, chosenRecordFields, fieldHolder, hasRecordFields, missingValues, otherInputs, readValue, recordInput, requiredFields, stepConnection, writeValue,
  type ActionFieldsResponse, type ActionInput, type ActionValue, type RecordField, type ValueSource,
} from "@/lib/workflows/action-values"

const CONTROL = "w-full min-h-9 rounded-md border border-border bg-secondary px-3 text-sm focus:outline-none focus:ring-1 focus:ring-ring"
const HELP = "text-xs text-muted-foreground mt-1"

const NOT_READ: Record<string, string> = {
  not_connected: "Connect the app to choose its fields.",
  sign_in_again: "Sign in to the app again to choose its fields.",
  not_allowed: "This connection isn't allowed to read the app's fields.",
  busy: "Too many requests to this app just now. Try again in a moment.",
  unavailable: "The app's fields couldn't be read.",
}

interface EarlierStep { id: string; name: string }

function TypedValue({ id, input, value, onChange }: {
  id: string; input: ActionInput; value: unknown; onChange: (value: unknown) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  if (input.kind === "yesno") {
    return (
      <select id={id} className={CONTROL} value={value === undefined || value === "" ? "" : String(value)}
        onChange={(e) => onChange(e.target.value === "" ? undefined : e.target.value === "true")}>
        <option value="">Choose…</option>
        <option value="true">Yes</option>
        <option value="false">No</option>
      </select>
    )
  }
  if (input.kind === "choice" && input.several) {
    const picked = String(value ?? "").split(";").filter(Boolean)
    return (
      <div role="group" aria-labelledby={`${id}-label`} className="space-y-1">
        {input.choices?.map((choice) => (
          <label key={choice.value} className="flex min-h-8 items-center gap-2 text-sm">
            <input type="checkbox" checked={picked.includes(choice.value)} onChange={(e) => {
              const next = e.target.checked ? [...picked, choice.value] : picked.filter((v) => v !== choice.value)
              onChange(next.length ? next.join(";") : undefined)
            }} />
            {choice.label}
          </label>
        ))}
      </div>
    )
  }
  if (input.kind === "choice") {
    const known = input.choices?.some((choice) => choice.value === value)
    return (
      <select id={id} className={CONTROL} value={String(value ?? "")} onChange={(e) => onChange(e.target.value || undefined)}>
        <option value="">Choose…</option>
        {value !== undefined && value !== "" && !known && <option value={String(value)}>{String(value)} (no longer offered)</option>}
        {input.choices?.map((choice) => <option key={choice.value} value={choice.value}>{choice.label}</option>)}
      </select>
    )
  }
  if (input.kind === "json") {
    const shown = draft ?? (value === undefined ? "" : JSON.stringify(value, null, 2))
    let broken = false
    try { if (shown.trim()) JSON.parse(shown) } catch { broken = true }
    return (
      <>
        <textarea id={id} className={`${CONTROL} h-24 py-2 font-mono`} value={shown} aria-invalid={broken} spellCheck={false}
          onChange={(e) => {
            setDraft(e.target.value)
            if (!e.target.value.trim()) return onChange(undefined)
            try { onChange(JSON.parse(e.target.value)) } catch { /* Kept on screen and marked until it can be read. */ }
          }} />
        {broken && <p role="alert" className="mt-1 text-xs text-destructive">This isn&apos;t valid JSON, so the last valid version is what&apos;s saved.</p>}
      </>
    )
  }
  if (input.kind === "list") {
    const shown = draft ?? (Array.isArray(value) ? value.join("\n") : String(value ?? ""))
    return (
      <>
        <textarea id={id} className={`${CONTROL} h-20 py-2`} value={shown} onChange={(e) => {
          setDraft(e.target.value)
          const lines = e.target.value.split("\n").map((line) => line.trim()).filter(Boolean)
          onChange(lines.length ? lines : undefined)
        }} />
        <p className={HELP}>One per line.</p>
      </>
    )
  }
  return (
    <Input id={id} inputMode={input.kind === "number" ? "decimal" : undefined} value={draft ?? String(value ?? "")}
      className="h-9 border-border bg-secondary text-sm"
      onChange={(e) => {
        const text = e.target.value
        setDraft(text)
        const number = Number(text)
        onChange(!text.trim() ? undefined : input.kind === "number" && Number.isFinite(number) ? number : text)
      }} />
  )
}

function ValueRow({ input, value, earlier, inLoop, canEmpty = false, onChange, onRemove }: {
  input: ActionInput; value: ActionValue | undefined; earlier: EarlierStep[]; inLoop: boolean; canEmpty?: boolean
  onChange: (next: ActionValue | undefined) => void; onRemove?: () => void
}) {
  const id = useId()
  const source: ValueSource = value?.source ?? "typed"
  const choose = (next: ValueSource) =>
    onChange(next === "typed" ? undefined : next === "step" ? { source: "step", stepId: earlier[0]?.id ?? "", path: "" } : next === "clear" ? { source: "clear" } : { source: next, path: "" })
  return (
    <div data-action-value={input.key}>
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <label id={`${id}-label`} htmlFor={id} className="text-xs font-medium text-muted-foreground">
          {input.label}
          {input.required && <span className="ml-1 font-normal">(required)</span>}
        </label>
        {onRemove && (
          <Button type="button" variant="ghost" size="icon" className="h-8 w-8" aria-label={`Remove ${input.label}`} onClick={onRemove}>
            <X className="h-4 w-4" />
          </Button>
        )}
      </div>
      {source === "template" ? (
        <div className="flex items-center justify-between gap-2 text-sm">
          <span>Set when this workflow was installed</span>
          <Button type="button" variant="outline" size="sm" onClick={() => onChange(undefined)}>Change</Button>
        </div>
      ) : (
        <div className="space-y-2">
          <select aria-label={`Where ${input.label} comes from`} className={CONTROL} value={source}
            onChange={(e) => choose(e.target.value as ValueSource)}>
            <option value="typed">Type it here</option>
            <option value="step" disabled={!earlier.length}>From an earlier step</option>
            <option value="event">From the event that starts the run</option>
            {(inLoop || source === "item") && <option value="item">From the item the loop is at</option>}
            {(canEmpty || source === "clear") && <option value="clear">Empty this field</option>}
          </select>
          {source === "typed" && (
            <TypedValue key={input.key} id={id} input={input} value={value?.value}
              onChange={(next) => onChange(next === undefined ? undefined : { source: "typed", value: next })} />
          )}
          {source === "clear" && <p className={HELP}>Whatever the record holds here is removed.</p>}
          {source === "step" && (
            <select aria-label={`Step that gives ${input.label}`} className={CONTROL} value={value?.stepId ?? ""}
              onChange={(e) => onChange({ source: "step", stepId: e.target.value, path: value?.path ?? "" })}>
              {!earlier.some((step) => step.id === value?.stepId) && <option value={value?.stepId ?? ""}>Choose a step…</option>}
              {earlier.map((step) => <option key={step.id} value={step.id}>{step.name}</option>)}
            </select>
          )}
          {(source === "step" || source === "event" || source === "item") && (
            <>
              <Input id={id} value={value?.path ?? ""} placeholder={source === "event" ? "deal.id" : source === "item" ? "id" : "records"}
                className="h-9 border-border bg-secondary font-mono text-sm" spellCheck={false} autoCapitalize="none"
                onChange={(e) => onChange({ source, stepId: value?.stepId, path: e.target.value })} />
              <p className={HELP}>The name of the value. Use dots to go inside a group, like deal.id.{source === "step" && (input.kind === "json" || input.kind === "list") && " Leave it empty to use everything the step returned."}{source === "item" && " Leave it empty if the list holds plain values, like IDs."}</p>
            </>
          )}
        </div>
      )}
      {input.help && source === "typed" && <p className={HELP}>{input.help}</p>}
    </div>
  )
}

/** Every value a connector step sends, read from and written to the step itself. */
export function ActionValuesForm({ action, changesRecords, config, earlier, inLoop = false, onChange }: {
  action: string
  changesRecords: boolean
  config: Record<string, unknown>
  earlier: EarlierStep[]
  /** A loop comes before this step, so it can use the item the loop is at. */
  inLoop?: boolean
  onChange: (config: Record<string, unknown>) => void
}) {
  const withRecord = hasRecordFields(action)
  const connection = stepConnection(config)
  const { data, error, isLoading, mutate } = useSWR<ActionFieldsResponse>(
    `/api/connectors/catalog/fields/${encodeURIComponent(action)}${connection ? `?connector_id=${connection}` : ""}`, fetcher, { revalidateOnFocus: false },
  )
  const [adding, setAdding] = useState<string[]>([])
  const described = actionInputs(action, data?.inputs)
  const holder = fieldHolder(action, config)
  const others = otherInputs(config, described, withRecord ? holder : undefined)
  const inputs = [...described, ...others]
  const set = chosenRecordFields(config, holder)
  const needed = withRecord ? requiredFields(action) : []
  const shown = [...needed, ...[...set, ...adding.filter((name) => !set.includes(name))].filter((name) => !needed.includes(name))]
  // Salesforce takes a field's name in any case.
  const spelled = (name: string) => (action.startsWith("salesforce.") ? name.toLowerCase() : name)
  const known = new Map((data?.fields ?? []).map((field) => [spelled(field.name), field]))
  const state = error ? "unavailable" : data?.state
  const label = (field: RecordField) => `${field.label}${field.custom ? " (custom)" : ""}`
  const comesFromOutside = inputs.map((i) => i.key).concat(shown.map((name) => `${holder}.${name}`))
    .some((key) => ["step", "event", "item"].includes(readValue(config, key)?.source ?? ""))

  const missing = missingValues(config, [...inputs, ...shown.map((name) => {
    const field = known.get(spelled(name))
    return { key: `${holder}.${name}`, label: field?.label ?? name, kind: "text" as const, required: true }
  })])
  if (withRecord && state === "ready" && !shown.length) missing.push("at least one field")

  if (isLoading && !inputs.length && !shown.length) return <p role="status" className="text-xs text-muted-foreground">Loading what this action takes…</p>
  const undescribed = !isLoading && !data?.inputs && <p className="text-xs text-muted-foreground">There&apos;s no list of what this action takes, so only what this step already sends is shown.</p>
  if (!inputs.length && !withRecord) return undescribed || <p className="text-xs text-muted-foreground">This action needs no other details.</p>
  return (
    <div className="space-y-4" data-action-values={action}>
      <h4 className="text-sm font-medium text-foreground">Details to send</h4>
      {undescribed}
      {inputs.map((input) => (
        <ValueRow key={input.key} input={input} value={readValue(config, input.key)} earlier={earlier} inLoop={inLoop}
          onChange={(next) => onChange(writeValue(config, input.key, next))}
          onRemove={others.includes(input) ? () => onChange(writeValue(config, input.key, undefined)) : undefined} />
      ))}
      {withRecord && (
        <div className="space-y-4">
          <h5 className="text-xs font-medium text-foreground">Fields to set</h5>
          {shown.map((name) => {
            const field = known.get(spelled(name))
            const key = `${holder}.${name}`
            return (
              <div key={name}>
                <ValueRow input={field ? { ...recordInput(holder, field), key, label: label(field), required: needed.includes(name) } : { key, label: name, kind: "text", required: needed.includes(name) }}
                  value={readValue(config, key)} earlier={earlier} inLoop={inLoop} canEmpty={action.endsWith(".update")}
                  onChange={(next) => {
                    if (!next) setAdding((names) => [...new Set([...names, name])])
                    onChange(writeValue(config, key, next))
                  }}
                  onRemove={needed.includes(name) ? undefined : () => { setAdding((names) => names.filter((n) => n !== name)); onChange(writeValue(config, key, undefined)) }} />
                {state === "ready" && !field && (
                  <p role="alert" className="mt-1 text-xs text-destructive">The app no longer has this field, or won&apos;t let it be set. The change will be refused.</p>
                )}
              </div>
            )
          })}
          {state === "ready" ? (
            <div className="flex items-center gap-2">
              <Plus aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
              <select aria-label="Add a field" className={CONTROL} value="" onChange={(e) => e.target.value && setAdding((names) => [...names, e.target.value])}>
                <option value="">Add a field…</option>
                {data!.fields.filter((field) => !shown.some((name) => spelled(name) === spelled(field.name))).map((field) => <option key={field.name} value={field.name}>{label(field)}</option>)}
              </select>
            </div>
          ) : isLoading ? <p role="status" className="text-xs text-muted-foreground">Reading fields from the app…</p> : (
            <div role="alert" className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
              <span>{NOT_READ[state ?? "unavailable"] ?? NOT_READ.unavailable}</span>
              <Button type="button" variant="outline" size="sm" onClick={() => void mutate()}>Try again</Button>
            </div>
          )}
        </div>
      )}
      {missing.length > 0 && <p role="status" className="text-xs text-muted-foreground">Still needed: {missing.join(", ")}.</p>}
      {changesRecords && comesFromOutside && (
        <p className="rounded-md border border-border bg-secondary/50 p-2 text-xs text-foreground">
          Put an approval step before this one, and after the steps it takes values from. Someone has to see the actual values first, or the change is refused.
        </p>
      )}
    </div>
  )
}
