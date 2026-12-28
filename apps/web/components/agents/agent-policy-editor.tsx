"use client"

import { useRef, useState } from "react"
import useSWR from "swr"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { agentDisplayName } from "@/lib/agents-roster"
import { plainLabel } from "@/lib/display-names"
import {
  agentIdentityApi,
  agentsApi,
  type AgentIdentityRecord,
} from "@/lib/api"

const ACTION_KINDS = ["read", "write", "delete"] as const
const OVERRIDE_OPTIONS = [
  ["always_approve", "Always needs approval"],
  ["always_deny", "Always denied"],
  ["auto_run", "Runs without approval"],
] as const

function listText(values: string[] | undefined) {
  return (values ?? []).join("\n")
}
function parseLines(value: string) {
  return value
    .split(/[\n,]/)
    .map((item) => item.trim())
    .filter(Boolean)
}
/** Change one rule and leave every other saved rule, and its order, exactly as it was. */
function withOverride(current: Record<string, string>, kind: string, option: string) {
  if (option) return { ...current, [kind]: option }
  const next = { ...current }
  delete next[kind]
  return next
}

export function AgentPolicyEditor({
  agentId,
  record,
  onSaved,
}: {
  agentId: string
  record: AgentIdentityRecord | null
  onSaved: (record: AgentIdentityRecord) => void
}) {
  const [open, setOpen] = useState(false)
  const [trust, setTrust] = useState("read_only")
  const [limits, setLimits] = useState({ actions: "", tokens: "", spend: "" })
  const [patterns, setPatterns] = useState("")
  const [scopes, setScopes] = useState("")
  const [kinds, setKinds] = useState<string[]>(["read"])
  const [overrides, setOverrides] = useState<Record<string, string>>({})
  const [canDelegate, setCanDelegate] = useState(false)
  const [baseline, setBaseline] = useState<AgentIdentityRecord | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [grantReason, setGrantReason] = useState("")
  const [granteeId, setGranteeId] = useState("")
  const [expires, setExpires] = useState("60")
  const [grantBusy, setGrantBusy] = useState(false)
  const [revokeId, setRevokeId] = useState<string | null>(null)
  const busy = useRef(false)
  const {
    data: grantsData,
    error: grantsError,
    mutate: mutateGrants,
  } = useSWR(open ? `agent/${agentId}/delegations` : null, () =>
    agentIdentityApi.listDelegations(agentId),
  )
  const { data: agentsData } = useSWR(open ? "policy/agents" : null, () =>
    agentsApi.list(),
  )
  const grants = grantsData?.grants ?? []
  const agents = agentsData?.agents ?? []
  function changeOpen(next: boolean) {
    if (busy.current || grantBusy || revokeId) return
    if (next) {
      setBaseline(record)
      setTrust(record?.trustLevel || "read_only")
      setLimits({
        actions: record?.maxActionsPerDay?.toString() ?? "",
        tokens: record?.maxTokensPerDay?.toString() ?? "",
        spend: record?.maxSpendUsdPerDay?.toString() ?? "",
      })
      setPatterns(listText(record?.allowedToolPatterns))
      setScopes(listText(record?.allowedDataScopes))
      setKinds(record?.allowedActionKinds?.length ? record.allowedActionKinds : ["read"])
      setOverrides({ ...(record?.approvalRuleOverrides ?? {}) })
      setCanDelegate(Boolean(record?.canDelegate))
      setGrantReason("")
      setGranteeId("")
      setExpires("60")
      setError(null)
    }
    setOpen(next)
  }
  function parseLimit(value: string, integer: boolean) {
    if (!value.trim()) return null
    const number = Number(value)
    if (!Number.isFinite(number) || number < 0) return undefined
    if (integer && !Number.isSafeInteger(number)) return undefined
    return number
  }
  async function save() {
    if (busy.current) return
    const actions = parseLimit(limits.actions, true)
    const tokens = parseLimit(limits.tokens, true)
    const spend = parseLimit(limits.spend, false)
    if (actions === undefined || tokens === undefined || spend === undefined) {
      setError("Limits can't be negative. Actions and tokens must be whole numbers.")
      return
    }
    busy.current = true
    setSaving(true)
    setError(null)
    try {
      const result = await agentIdentityApi.upsert(agentId, {
        ...baseline,
        trustLevel: trust,
        allowedToolPatterns: parseLines(patterns),
        allowedActionKinds: kinds,
        allowedDataScopes: parseLines(scopes),
        approvalRuleOverrides: overrides,
        canDelegate,
        maxActionsPerDay: actions,
        maxTokensPerDay: tokens,
        maxSpendUsdPerDay: spend,
      })
      onSaved(result.identity)
      setOpen(false)
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save these rules")
    } finally {
      busy.current = false
      setSaving(false)
    }
  }
  async function grant() {
    if (grantBusy || !granteeId.trim()) {
      setError("Choose an agent.")
      return
    }
    const minutes = Number(expires)
    if (!Number.isSafeInteger(minutes) || minutes < 1) {
      setError("Enter a whole number of minutes.")
      return
    }
    setGrantBusy(true)
    setError(null)
    try {
      const result = await agentIdentityApi.createDelegation(agentId, {
        grantorAgentId: agentId,
        granteeAgentId: granteeId.trim(),
        reason: grantReason.trim() || undefined,
        expiresInMinutes: minutes,
        delegatedPermissions: { trustLevel: trust },
      })
      if (!result.grant) {
        throw new Error("Gravitre couldn't confirm the hand-over was saved.")
      }
      setGrantReason("")
      await mutateGrants()
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not hand over permissions")
    } finally {
      setGrantBusy(false)
    }
  }
  async function revoke(grantId: string) {
    if (revokeId) return
    setRevokeId(grantId)
    setError(null)
    try {
      await agentIdentityApi.revokeDelegation(agentId, grantId)
      await mutateGrants()
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not take the permissions back")
    } finally {
      setRevokeId(null)
    }
  }
  const locked = saving || grantBusy || Boolean(revokeId)
  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogTrigger asChild>
        <Button className="min-h-11" variant="outline">
          Edit rules
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[85dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>What this agent may do</DialogTitle>
          <DialogDescription>
            Your organization&apos;s rules and app permissions still apply.
          </DialogDescription>
        </DialogHeader>
        <fieldset disabled={locked} className="min-w-0 space-y-5">
          <label className="block space-y-2 text-sm">
            <span className="font-medium">How much it can do on its own</span>
            <select
              className="min-h-11 w-full rounded-md border bg-background px-3"
              value={trust}
              onChange={(e) => setTrust(e.target.value)}
            >
              {!["read_only", "write_with_approval", "autonomous"].includes(
                trust,
              ) && <option value={trust}>{plainLabel(trust)}</option>}
              <option value="read_only">Read only</option>
              <option value="write_with_approval">Acts with approval</option>
              <option value="autonomous">Acts within your rules</option>
            </select>
          </label>
          <div className="divide-y border-y border-[color:var(--g-border-default)]">
            {(
              [
                ["actions", "Actions per day"],
                ["tokens", "Tokens per day"],
                ["spend", "Spend per day (USD)"],
              ] as const
            ).map(([key, label]) => (
              <label
                key={key}
                className="grid gap-2 py-4 text-sm sm:grid-cols-2 sm:items-center"
              >
                <span>{label}</span>
                <input
                  aria-label={label}
                  className="min-h-11 min-w-0 rounded-md border bg-background px-3"
                  type="number"
                  min="0"
                  step={key === "spend" ? "any" : "1"}
                  value={limits[key]}
                  onChange={(e) =>
                    setLimits({ ...limits, [key]: e.target.value })
                  }
                  placeholder="No limit"
                />
              </label>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            Leave blank for no limit. Zero stops the agent.
          </p>
          <label className="block space-y-2 text-sm">
            <span className="font-medium">Allowed actions, one per line</span>
            <textarea
              aria-label="Allowed actions, one per line"
              className="min-h-24 w-full rounded-md border bg-background px-3 py-2"
              value={patterns}
              onChange={(e) => setPatterns(e.target.value)}
              placeholder="hubspot.*&#10;slack.messages.send"
            />
          </label>
          <fieldset className="space-y-2 text-sm">
            <legend className="font-medium">Kinds of action</legend>
            <div className="flex flex-wrap gap-3">
              {ACTION_KINDS.map((kind) => (
                <label key={kind} className="flex min-h-11 items-center gap-2">
                  <input
                    type="checkbox"
                    checked={kinds.includes(kind)}
                    onChange={(e) =>
                      setKinds((current) =>
                        e.target.checked
                          ? [...current, kind]
                          : current.filter((item) => item !== kind),
                      )
                    }
                  />
                  {plainLabel(kind)}
                </label>
              ))}
            </div>
          </fieldset>
          <label className="block space-y-2 text-sm">
            <span className="font-medium">Data it can use, one per line</span>
            <textarea
              aria-label="Data it can use, one per line"
              className="min-h-20 w-full rounded-md border bg-background px-3 py-2"
              value={scopes}
              onChange={(e) => setScopes(e.target.value)}
              placeholder="org&#10;crm.contacts"
            />
          </label>
          <fieldset className="space-y-2 text-sm">
            <legend className="font-medium">Approval exceptions</legend>
            {[...new Set([...ACTION_KINDS, ...Object.keys(overrides)])].map((kind) => {
              const saved = overrides[kind] ?? ""
              return (
                <label key={kind} className="grid gap-2 sm:grid-cols-2 sm:items-center">
                  <span>{plainLabel(kind)}</span>
                  <select
                    aria-label={`Approval exception for ${plainLabel(kind)}`}
                    className="min-h-11 w-full min-w-0 rounded-md border bg-background px-3"
                    value={saved}
                    onChange={(e) => setOverrides((current) => withOverride(current, kind, e.target.value))}
                  >
                    <option value="">No exception</option>
                    {OVERRIDE_OPTIONS.map(([id, label]) => (
                      <option key={id} value={id}>{label}</option>
                    ))}
                    {saved && !OVERRIDE_OPTIONS.some(([id]) => id === saved) ? (
                      <option value={saved}>{plainLabel(saved)}</option>
                    ) : null}
                  </select>
                </label>
              )
            })}
          </fieldset>
          <label className="flex min-h-11 items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={canDelegate}
              onChange={(e) => setCanDelegate(e.target.checked)}
            />
            Other agents can hand this agent their permissions
          </label>
          <section className="space-y-3 border-t border-[color:var(--g-border-default)] pt-4">
            <h3 className="text-sm font-medium">Permissions handed to other agents</h3>
            {grantsError ? (
              <p role="alert" className="text-sm text-destructive">
                These could not be loaded.
              </p>
            ) : grants.length ? (
              <ul className="divide-y border-y">
                {grants.map((grant) => {
                  const id = String(grant.id ?? "")
                  const revoked = Boolean(grant.revokedAt ?? grant.revoked_at)
                  return (
                    <li key={id || String(grant.createdAt)} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
                      <span>
                        {agentDisplayName(
                          agents.find((agent) => agent.id === (grant.granteeAgentId ?? grant.grantee_agent_id))?.name,
                          "An agent no longer on your team",
                        )}
                        {revoked ? " · Taken back" : ""}
                      </span>
                      {id && !revoked ? (
                        <Button
                          type="button"
                          variant="ghost"
                          className="min-h-11"
                          disabled={locked}
                          onClick={() => void revoke(id)}
                        >
                          {revokeId === id ? "Taking back…" : "Take back"}
                        </Button>
                      ) : null}
                    </li>
                  )
                })}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">None yet.</p>
            )}
            <label className="block space-y-2 text-sm">
              <span className="font-medium">Hand permissions to</span>
              <select
                aria-label="Hand permissions to"
                className="min-h-11 w-full rounded-md border bg-background px-3"
                value={granteeId}
                onChange={(e) => setGranteeId(e.target.value)}
              >
                <option value="">Select an agent</option>
                {agents
                  .filter((agent) => agent.id && agent.id !== agentId)
                  .map((agent) => (
                    <option key={agent.id} value={agent.id}>
                      {agentDisplayName(agent.name)}
                    </option>
                  ))}
              </select>
            </label>
            <label className="block space-y-2 text-sm">
              <span className="font-medium">Reason</span>
              <input
                aria-label="Reason"
                className="min-h-11 w-full rounded-md border bg-background px-3"
                value={grantReason}
                onChange={(e) => setGrantReason(e.target.value)}
              />
            </label>
            <label className="block space-y-2 text-sm">
              <span className="font-medium">Ends after (minutes)</span>
              <input
                aria-label="Ends after (minutes)"
                className="min-h-11 w-full rounded-md border bg-background px-3"
                type="number"
                min="1"
                value={expires}
                onChange={(e) => setExpires(e.target.value)}
              />
            </label>
            <Button
              type="button"
              variant="outline"
              className="min-h-11"
              disabled={locked}
              onClick={() => void grant()}
            >
              {grantBusy ? "Handing over…" : "Hand over permissions"}
            </Button>
          </section>
        </fieldset>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <DialogFooter>
          <Button
            className="min-h-11"
            variant="outline"
            disabled={locked}
            onClick={() => changeOpen(false)}
          >
            Cancel
          </Button>
          <Button
            className="min-h-11"
            disabled={locked}
            onClick={() => void save()}
          >
            {saving ? "Saving…" : "Save rules"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
