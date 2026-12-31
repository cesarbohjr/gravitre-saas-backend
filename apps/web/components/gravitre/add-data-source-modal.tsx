"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import Link from "next/link"
import useSWR from "swr"
import {
  Activity,
  ArrowRight,
  Check,
  CircleAlert,
  Cloud,
  Database,
  FileText,
  Globe,
  HardDrive,
  Loader2,
  Search,
  Server,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { cn } from "@/lib/utils"
import { fetcher as apiFetcher } from "@/lib/fetcher"
import { sourcesApi } from "@/lib/api"
import { sourceTypeVendorKey } from "@/lib/brand-vendor"
import { ConnectorIcon, hasConnectorBrandLogo } from "@/components/gravitre/connector-icon"
import type {
  CreateSourceRequest,
  DataSourceConnectionField,
  DataSourceTypeDefinition,
} from "@/types/api"

const ICON_MAP: Record<string, typeof Database> = {
  database: Database,
  cloud: Cloud,
  leaf: HardDrive,
  file: FileText,
  globe: Globe,
  search: Search,
  stream: Activity,
  webhook: Globe,
  table: Server,
}

interface AddDataSourceModalProps {
  open: boolean
  onClose: () => void
  onCreate: (data: CreateSourceRequest) => Promise<void>
  creating: boolean
  /** Opens straight on this source type's connection step (e.g. "snowflake"), when the catalog has it. */
  initialTypeId?: string | null
}

function FieldInput({
  field,
  value,
  onChange,
}: {
  field: DataSourceConnectionField
  value: string | number | boolean
  onChange: (value: string | number | boolean) => void
}) {
  const baseClass =
    "mt-2 w-full rounded-md border border-border bg-secondary px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary/50 focus:outline-none"

  if (field.type === "boolean") {
    return (
      <label className="mt-2 flex items-center gap-2 text-sm text-foreground">
        <input
          type="checkbox"
          checked={Boolean(value)}
          onChange={(event) => onChange(event.target.checked)}
          className="rounded border-border"
        />
        {field.label}
      </label>
    )
  }

  if (field.type === "textarea") {
    return (
      <textarea
        id={`source-field-${field.key}`}
        rows={4}
        placeholder={field.placeholder}
        value={String(value ?? "")}
        onChange={(event) => onChange(event.target.value)}
        className={cn(baseClass, "font-mono text-xs")}
      />
    )
  }

  if (field.type === "select" && field.options?.length) {
    return (
      <select
        id={`source-field-${field.key}`}
        value={String(value ?? field.default ?? field.options[0]?.value ?? "")}
        onChange={(event) => onChange(event.target.value)}
        className={baseClass}
      >
        {field.options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    )
  }

  return (
    <input
      id={`source-field-${field.key}`}
      type={field.type === "password" ? "password" : field.type === "number" ? "number" : "text"}
      placeholder={field.placeholder}
      value={value === undefined || value === null ? "" : String(value)}
      onChange={(event) =>
        onChange(field.type === "number" ? Number(event.target.value) : event.target.value)
      }
      className={cn(baseClass, field.key.includes("connection") && "font-mono")}
    />
  )
}

export function AddDataSourceModal({ open, onClose, onCreate, creating, initialTypeId }: AddDataSourceModalProps) {
  const [step, setStep] = useState(1)
  const [selectedType, setSelectedType] = useState<DataSourceTypeDefinition | null>(null)
  const [search, setSearch] = useState("")
  const [category, setCategory] = useState<string | null>(null)
  const [sourceName, setSourceName] = useState("")
  const [config, setConfig] = useState<Record<string, string | number | boolean>>({})
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState<Awaited<ReturnType<typeof sourcesApi.testConnection>> | null>(null)
  const [testError, setTestError] = useState<string | null>(null)

  const { data: typesPayload, isLoading: typesLoading, error: typesError } = useSWR(
    open ? "/api/sources/types" : null,
    apiFetcher,
    { revalidateOnFocus: false }
  )

  const { data: connectorsPayload } = useSWR(
    open && selectedType?.oauthVendor ? `/api/sources/connectors?vendor=${selectedType.oauthVendor}` : null,
    apiFetcher,
    { revalidateOnFocus: false }
  )

  const linkedConnectors =
    (connectorsPayload as { connectors?: Array<{ id: string; name: string; status: string }> } | undefined)
      ?.connectors ?? []

  const types = useMemo(() => {
    const raw = (typesPayload as { types?: DataSourceTypeDefinition[] } | undefined)?.types ?? []
    const shown = raw.filter((type) => {
      if (category && type.category !== category) return false
      if (!search.trim()) return true
      const q = search.trim().toLowerCase()
      return type.name.toLowerCase().includes(q) || type.id.includes(q)
    })
    // What can be added comes first; the rest stay listed so a search still finds them.
    return [...shown.filter((type) => type.canConnect !== false), ...shown.filter((type) => type.canConnect === false)]
  }, [typesPayload, category, search])

  const categories = (typesPayload as { categories?: Array<{ id: string; label: string }> } | undefined)
    ?.categories ?? []

  const resetAndClose = () => {
    onClose()
    setStep(1)
    setSelectedType(null)
    setSearch("")
    setCategory(null)
    setTestResult(null)
    setTestError(null)
    setSourceName("")
    setConfig({})
  }

  const handleSelectType = (type: DataSourceTypeDefinition) => {
    setSelectedType(type)
    setSourceName(type.name.toLowerCase().replace(/[^a-z0-9]+/g, "-"))
    const defaults: Record<string, string | number | boolean> = {}
    for (const field of type.connectionFields) {
      if (field.default !== undefined) defaults[field.key] = field.default
    }
    setConfig(defaults)
    setStep(2)
  }

  const allTypes = (typesPayload as { types?: DataSourceTypeDefinition[] } | undefined)?.types
  const preselectedRef = useRef<string | null>(null)
  useEffect(() => {
    if (!open) {
      preselectedRef.current = null
      return
    }
    if (!initialTypeId || preselectedRef.current === initialTypeId || !allTypes) return
    const match = allTypes.find((type) => type.id === initialTypeId)
    preselectedRef.current = initialTypeId
    if (match && match.canConnect !== false) handleSelectType(match)
  }, [open, initialTypeId, allTypes])

  /** Required details still empty, by name. A connection string stands in for the separate ones. */
  const missing = (selectedType?.connectionFields ?? [])
    .filter((field) => field.required && !(typeof config.connection_string === "string" && config.connection_string.trim()) && !String(config[field.key] ?? "").trim())
    .map((field) => field.label)

  const signInUnproven = testResult?.success === true && testResult.signInChecked === false

  const handleTest = async () => {
    if (!selectedType) return
    setTesting(true)
    setTestError(null)
    setTestResult(null)
    try {
      const result = await sourcesApi.testConnection({
        typeId: selectedType.id,
        config,
        connectionString:
          typeof config.connection_string === "string" ? config.connection_string : undefined,
      })
      setTestResult(result)
    } catch (err) {
      setTestError(err instanceof Error ? err.message : "Connection test failed")
    } finally {
      setTesting(false)
    }
  }

  const handleCreateSource = async () => {
    if (!selectedType || !sourceName.trim()) return
    await onCreate({
      name: sourceName.trim(),
      type: selectedType.name,
      typeId: selectedType.id,
      description: `${selectedType.name} data source`,
      config,
      connectionString:
        typeof config.connection_string === "string" ? config.connection_string : undefined,
    })
    resetAndClose()
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !next && resetAndClose()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-hidden p-0">
        <DialogHeader className="border-b border-divide px-5 py-4 text-left">
          {/* pr-8 keeps the title clear of the absolute top-right close button */}
          <DialogTitle className="pr-8">
            {step === 1 && "Add Data Source"}
            {step === 2 && `Configure ${selectedType?.name ?? "Connection"}`}
            {step === 3 && "Test & Connect"}
          </DialogTitle>
        </DialogHeader>

        <div className="flex items-center gap-1.5 border-b border-divide px-5 py-2">
          {[1, 2, 3].map((s) => (
            <div
              key={s}
              className={cn(
                "h-1.5 flex-1 rounded-full transition-colors",
                s <= step ? "bg-primary" : "bg-secondary"
              )}
            />
          ))}
        </div>

        {step === 1 && (
          <div className="space-y-4 px-5 pb-5">
            <div className="flex flex-col gap-3 sm:flex-row">
              <div className="relative flex-1">
                <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <input
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Search data sources"
                  aria-label="Search data sources"
                  className="w-full rounded-md border border-border bg-secondary py-2 pl-9 pr-3 text-sm"
                />
              </div>
            </div>

            <div className="flex gap-1 overflow-x-auto pb-1" role="tablist" aria-label="Data source categories">
              <button
                type="button"
                onClick={() => setCategory(null)}
                className={cn(
                  "rounded-full px-3 py-1 text-xs font-medium",
                  category === null ? "bg-primary text-primary-foreground" : "bg-secondary text-muted-foreground"
                )}
              >
                All
              </button>
              {categories.map((cat) => (
                <button
                  key={cat.id}
                  type="button"
                  onClick={() => setCategory(cat.id)}
                  className={cn(
                    "rounded-full px-3 py-1 text-xs font-medium",
                    category === cat.id ? "bg-primary text-primary-foreground" : "bg-secondary text-muted-foreground"
                  )}
                >
                  {cat.label}
                </button>
              ))}
            </div>

            {typesLoading ? (
              <div role="status" className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground">
                <Loader2 className="h-6 w-6 animate-spin text-primary" aria-hidden />
                Loading data sources…
              </div>
            ) : typesError ? (
              <p role="alert" className="py-12 text-center text-sm text-danger-text">The list couldn&apos;t load. Close this and try again.</p>
            ) : types.length === 0 ? (
              <p role="status" className="py-12 text-center text-sm text-muted-foreground">Nothing matches your search.</p>
            ) : (
              <div className="grid max-h-[420px] grid-cols-2 gap-3 overflow-y-auto pr-1 sm:grid-cols-3">
                {types.map((type) => {
                  const FallbackIcon = ICON_MAP[type.icon] ?? Database
                  const vendorKey = sourceTypeVendorKey(type.id)
                  const useBrandLogo = hasConnectorBrandLogo(vendorKey)
                  return (
                    <button
                      key={type.id}
                      type="button"
                      onClick={() => handleSelectType(type)}
                      disabled={type.canConnect === false}
                      className="disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:border-border disabled:hover:bg-card flex items-center gap-3 rounded-[8px] border border-border bg-card p-3 text-left transition-colors hover:border-[color:var(--g-emerald)]/30 hover:bg-[color:var(--g-surface-2)]"
                    >
                      <ConnectorIcon
                        vendor={useBrandLogo ? vendorKey : undefined}
                        name={type.name}
                        size="sm"
                        showStatusIndicator={false}
                        icon={
                          useBrandLogo ? undefined : (
                            <FallbackIcon className="h-[55%] w-[55%] text-muted-foreground" />
                          )
                        }
                      />
                      <div className="min-w-0">
                        <span className="block truncate text-sm font-medium text-foreground">{type.name}</span>
                        <span className="block truncate text-[10px] text-muted-foreground">{type.canConnect === false ? "Not available yet" : type.categoryLabel}</span>
                      </div>
                    </button>
                  )
                })}
              </div>
            )}
            <p className="text-sm text-muted-foreground">
              Have a file instead?{" "}
              <Link href="/intelligence/data" className="font-medium text-primary hover:underline" onClick={resetAndClose}>
                Upload it under Intelligence, Data
              </Link>
            </p>
          </div>
        )}

        {step === 2 && selectedType && (
          <div className="max-h-[70vh] space-y-4 overflow-y-auto px-5 pb-5">
            <div>
              <label htmlFor="source-source-name" className="text-xs font-medium text-muted-foreground">
                Source name
              </label>
              <input id="source-source-name"
                type="text"
                value={sourceName}
                onChange={(event) => setSourceName(event.target.value)}
                className="mt-2 w-full rounded-md border border-border bg-secondary px-3 py-2 text-sm"
              />
            </div>

            {selectedType.oauthVendor && linkedConnectors.length > 0 ? (
              <div>
                <label htmlFor="source-linked-connector" className="text-xs font-medium text-muted-foreground">
                  Linked Connector *
                </label>
                <select id="source-linked-connector"
                  value={String(config.connector_id ?? "")}
                  onChange={(event) => setConfig((current) => ({ ...current, connector_id: event.target.value }))}
                  className="mt-2 w-full rounded-md border border-border bg-secondary px-3 py-2 text-sm"
                >
                  <option value="">Select a connected integration…</option>
                  {linkedConnectors.map((connector) => (
                    <option key={connector.id} value={connector.id}>
                      {connector.name} ({connector.status})
                    </option>
                  ))}
                </select>
                <p className="mt-2 text-[11px] text-muted-foreground">
                  Or connect one first from{" "}
                  <Link href="/connectors" className="text-primary underline">
                    Connectors
                  </Link>
                  .
                </p>
              </div>
            ) : null}

            {selectedType.connectionFields.map((field) => (
              field.key === "connector_id" && selectedType.oauthVendor && linkedConnectors.length > 0 ? null : (
              <div key={field.key}>
                {field.type !== "boolean" && (
                  <label htmlFor={`source-field-${field.key}`} className="text-xs font-medium text-muted-foreground">
                    {field.label}
                    {field.required ? " *" : ""}
                  </label>
                )}
                <FieldInput
                  field={field}
                  value={config[field.key] ?? ""}
                  onChange={(value) => setConfig((current) => ({ ...current, [field.key]: value }))}
                />
              </div>
              )
            ))}

            {missing.length || !sourceName.trim() ? (
              <p id="source-missing" className="text-xs text-muted-foreground">
                To continue, add: {[...(sourceName.trim() ? [] : ["Source name"]), ...missing].join(", ")}.
              </p>
            ) : null}

            <div className="flex justify-end gap-2 pt-4">
              <Button variant="outline" onClick={() => setStep(1)}>
                Back
              </Button>
              <Button
                onClick={() => setStep(3)}
                disabled={!sourceName.trim() || missing.length > 0}
                aria-describedby={missing.length || !sourceName.trim() ? "source-missing" : undefined}
              >
                Continue <ArrowRight className="ml-2 h-4 w-4" />
              </Button>
            </div>
          </div>
        )}

        {step === 3 && (
          <div className="space-y-4 px-5 pb-5">
            {!testing && !testResult && !testError && (
              <div className="py-6 text-center">
                <p className="mb-4 text-sm text-muted-foreground">
                  Test connectivity and discover schema before saving
                </p>
                <Button onClick={() => void handleTest()} className="gap-2">
                  <Activity className="h-4 w-4" />
                  Test connection
                </Button>
              </div>
            )}

            {testing && (
              <div className="py-6 text-center">
                <Loader2 className="mx-auto mb-3 h-8 w-8 animate-spin text-primary" />
                <p className="text-sm text-muted-foreground">Testing connection...</p>
              </div>
            )}

            {(testError || (testResult && !testResult.success)) && (
              <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/10 p-4 text-center text-sm text-danger-text">
                {testError ?? testResult?.message ?? "The connection test didn't pass."}
              </div>
            )}

            {testResult?.success && (
              <div className={cn("rounded-lg border p-4", signInUnproven ? "border-warning/30 bg-warning/10" : "border-success/30 bg-success/10")}>
                <div className="text-center" role="status">
                  {signInUnproven ? <CircleAlert className="mx-auto mb-2 h-8 w-8 text-warning" aria-hidden /> : <Check className="mx-auto mb-2 h-8 w-8 text-success" />}
                  <p className={cn("text-sm font-medium", signInUnproven ? "text-foreground" : "text-success-text")}>
                    {testResult.message ?? "Connection successful"}
                  </p>
                  {signInUnproven ? (
                    <p className="mt-1 text-xs text-muted-foreground">
                      You can still add it. It shows as “Sign-in not checked” until a check gets through.
                    </p>
                  ) : null}
                  <p className="mt-1 text-xs text-muted-foreground">
                    Found {testResult.tables ?? 0} tables
                    {(testResult.records ?? 0) > 0 ? `, ~${testResult.records} records` : ""}
                  </p>
                </div>
                {testResult.suggestions?.length ? (
                  <div className="mt-4 border-t border-success/20 pt-3">
                    <p className="mb-2 text-xs font-semibold text-muted-foreground">
                      Suggested questions after connect
                    </p>
                    <ul className="space-y-1 text-xs text-muted-foreground">
                      {testResult.suggestions.slice(0, 3).map((item) => (
                        <li key={item}>• {item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-4">
              <Button variant="outline" onClick={() => setStep(2)}>
                Back
              </Button>
              {(testError || (testResult && !testResult.success)) && !testing ? (
                <Button variant="outline" onClick={() => void handleTest()}>
                  Retry test
                </Button>
              ) : null}
              <Button
                onClick={() => void handleCreateSource()}
                disabled={!testResult?.success || creating || !sourceName.trim()}
                className="gap-2"
              >
                {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
                {creating ? "Adding..." : "Add Source"}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
