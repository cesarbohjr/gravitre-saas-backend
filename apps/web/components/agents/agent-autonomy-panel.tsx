"use client"

import type { ReactNode } from "react"
import useSWR from "swr"
import { Check, Eye, Hand, ShieldCheck, Zap } from "lucide-react"
import { agentIdentityApi } from "@/lib/api"
import { fetcher as apiFetcher } from "@/lib/fetcher"
import { AgentPolicyEditor } from "@/components/agents/agent-policy-editor"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { useOrgAdmin } from "@/lib/use-org-admin"
import { ProviderLogo } from "@/components/gravitre/provider-logo"
import { formatVendorLabel } from "@/lib/connectors"
import { cn } from "@/lib/utils"
import { permissionPhrase } from "@/lib/agents-roster"
import { plainLabel } from "@/lib/display-names"
import {
  deriveAutonomyLabel,
  type CapabilitySnapshot,
} from "@/lib/capabilities"

/**
 * Customer-facing autonomy labels derive from agent identity plus the
 * canonical WRITE-governance snapshot. Missing policy always fails closed to
 * ACT WITH APPROVAL.
 */
export const AUTONOMY_LEVELS = [
  {
    id: "read_only",
    label: "Read only",
    icon: Eye,
    summary: "Can look things up, but can't change anything.",
  },
  {
    id: "write_with_approval",
    label: "Acts with approval",
    icon: Hand,
    summary: "Prepares changes and waits for a person to approve them.",
  },
  {
    id: "autonomous",
    label: "Acts within your rules",
    icon: Zap,
    summary: "Makes only the changes your rules allow without asking.",
  },
] as const

export type AutonomyLevelId = (typeof AUTONOMY_LEVELS)[number]["id"]

type CapabilityProfile = {
  allowedConnectors?: string[]
  availableReadActions?: string[]
  availableWriteActions?: string[]
  approvalRequiredActions?: string[]
}

const OVERRIDE_LABEL: Record<string, string> = {
  always_approve: "Always needs approval",
  always_deny: "Always denied",
  auto_run: "Runs without approval",
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid gap-1 border-b border-[color:var(--g-border-subtle)] py-2.5 last:border-b-0 sm:grid-cols-[11rem_minmax(0,1fr)] sm:gap-4">
      <dt className="text-[12px] font-medium text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words text-[13px] text-foreground">
        {children}
      </dd>
    </div>
  )
}

function Chips({ items, empty }: { items: string[]; empty: string }) {
  if (!items.length)
    return <span className="text-muted-foreground">{empty}</span>
  return (
    <span className="flex flex-wrap gap-1.5">
      {items.map((item) => (
        <span
          key={item}
          className="rounded border border-[color:var(--g-border-default)] px-1.5 py-0.5 text-[12px] text-foreground dark:border-[color:var(--graphite-700)]"
        >
          {item}
        </span>
      ))}
    </span>
  )
}

export function AgentAutonomyPanel({
  agentId,
  className,
}: {
  agentId: string
  className?: string
}) {
  const { isAdmin } = useOrgAdmin()
  const {
    data: status,
    error,
    isLoading,
    mutate,
  } = useSWR(agentId ? `agent-identity-${agentId}` : null, () =>
    agentIdentityApi.get(agentId),
  )
  const {
    data: profile,
    error: profileError,
    isLoading: profileLoading,
    mutate: mutateProfile,
  } = useSWR<CapabilityProfile>(
    agentId ? `/api/agents/${agentId}/capabilities` : null,
    apiFetcher,
    {
      revalidateOnFocus: false,
    },
  )
  const {
    data: capabilitySnapshot,
    error: snapshotError,
    mutate: mutateSnapshot,
  } = useSWR<CapabilitySnapshot>(
    agentId ? "/api/capabilities" : null,
    apiFetcher,
    { revalidateOnFocus: false, dedupingInterval: 60_000 },
  )

  const record = status?.identity ?? null
  const storedTrustLevel =
    status?.effective?.trustLevel ?? record?.trustLevel ?? null
  const canonicalLabel = deriveAutonomyLabel(
    storedTrustLevel,
    record?.approvalRuleOverrides,
    capabilitySnapshot?.governance,
  )
  const effectiveLevel: AutonomyLevelId =
    canonicalLabel === "READ ONLY"
      ? "read_only"
      : canonicalLabel === "ACT WITHIN POLICY"
        ? "autonomous"
        : "write_with_approval"
  const level = status
    ? (AUTONOMY_LEVELS.find((l) => l.id === effectiveLevel) ?? null)
    : null
  const patterns =
    status?.effective?.allowedToolPatterns ?? record?.allowedToolPatterns ?? []
  const overrides = Object.entries(record?.approvalRuleOverrides ?? {})
  const connectors = profile?.allowedConnectors ?? []
  const missing = profileLoading || isLoading ? "Loading…" : "Not available right now"

  return (
    <section
      aria-labelledby="agent-autonomy-heading"
      data-review-surface="agent-autonomy"
      className={cn(
        "border-y border-[color:var(--g-border-default)] py-1",
        className,
      )}
    >
      <header className="flex flex-wrap items-baseline justify-between gap-2 py-3">
        <div>
          <h3
            id="agent-autonomy-heading"
            className="text-[13px] font-semibold text-foreground"
          >
            What this agent can do on its own
          </h3>
        </div>
        {record?.updatedAt ? (
          <span className="text-[11.5px] text-muted-foreground">
            Rules updated{" "}
            {new Date(record.updatedAt).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })}
          </span>
        ) : null}
      </header>

      {isAdmin && status ? (
        <div className="mb-3">
          <AgentPolicyEditor
            agentId={agentId}
            record={record}
            onSaved={(updated) => {
              void mutate({
                ...status,
                identity: updated,
                effective: undefined,
              })
              void mutateProfile()
              void mutateSnapshot()
            }}
          />
        </div>
      ) : null}
      {error || profileError || snapshotError ? (
        <WorkSectionErrorCard
          title="Could not refresh this agent's rules"
          error={error || profileError || snapshotError}
          onRetry={() => {
            void mutate()
            void mutateProfile()
            void mutateSnapshot()
          }}
        />
      ) : null}
      {isLoading && !status ? (
        <p className="py-2 text-sm text-muted-foreground">Loading rules…</p>
      ) : null}
      <div
        role="img"
        aria-label={
          level
            ? `What this agent can do on its own: ${level.label}`
            : "What this agent can do on its own: set by your organization's rules"
        }
        className="relative grid grid-cols-1 gap-px sm:grid-cols-3 overflow-hidden rounded-[10px] border border-[color:var(--g-border-default)] bg-[color:var(--g-border-subtle)] dark:border-[color:var(--graphite-700)]"
      >
        {AUTONOMY_LEVELS.map((option) => {
          const active = option.id === level?.id
          const Icon = option.icon
          return (
            <div
              key={option.id}
              data-autonomy-level={option.id}
              data-active={active ? "" : undefined}
              className={cn(
                "relative px-3 py-2.5",
                active
                  ? "bg-[color:var(--g-emerald-pale)] before:absolute before:inset-x-0 before:top-0 before:h-[2px] before:bg-[color:var(--g-emerald)] dark:bg-[color:var(--graphite-800)]"
                  : "bg-[color:var(--g-canvas)]",
              )}
            >
              <span
                className={cn(
                  "flex items-center gap-1.5 flex-wrap text-[12.5px] font-semibold",
                  active ? "text-foreground" : "text-muted-foreground",
                )}
              >
                <Icon className="h-3.5 w-3.5" aria-hidden />
                {option.label}
                {active ? (
                  <Check
                    className="ml-auto h-3.5 w-3.5 text-[color:var(--g-emerald-deep)]"
                    aria-hidden
                  />
                ) : null}
              </span>
              <span
                className={cn(
                  "mt-1 hidden text-[11.5px] leading-snug sm:block",
                  active ? "text-foreground/80" : "text-muted-foreground",
                )}
              >
                {option.summary}
              </span>
            </div>
          )
        })}
      </div>
      {!isLoading && !level ? (
        <p className="mt-2 text-[12px] text-muted-foreground">
          {error
            ? "This agent's rules could not be loaded."
            : "This agent has no rules of its own. Your organization's approval rules apply."}
        </p>
      ) : null}

      <dl className="mt-2">
        <Row label="Can read">
          <Chips
            items={(profile?.availableReadActions ?? []).map(permissionPhrase)}
            empty={
              !profile
                ? missing
                : "No app data yet"
            }
          />
        </Row>
        <Row label="Can change">
          {level?.id === "read_only" ? (
            <span className="text-muted-foreground">
              Nothing
            </span>
          ) : (
            <Chips
              items={(profile?.availableWriteActions ?? []).map(permissionPhrase)}
              empty={!profile ? missing : "Nothing in your apps yet"}
            />
          )}
        </Row>
        <Row label="Needs approval">
          {level?.id === "write_with_approval" ? (
            <span>Every change</span>
          ) : level?.id === "autonomous" ? (
            <span className="text-muted-foreground">
              Anything your rules don&apos;t allow, and all
              high-risk actions still require approval.
            </span>
          ) : level?.id === "read_only" ? (
            <span className="text-muted-foreground">Nothing to approve</span>
          ) : (
            <span className="text-muted-foreground">
              Set by your organization&apos;s rules
            </span>
          )}
          {overrides.length ? (
            <ul className="mt-1.5 space-y-1">
              {overrides.map(([kind, rule]) => (
                <li
                  key={kind}
                  className="flex items-center gap-1.5 text-[12px] text-muted-foreground"
                >
                  <ShieldCheck className="h-3 w-3" aria-hidden />
                  <span className="text-foreground">{permissionPhrase(kind)}:</span>{" "}
                  {OVERRIDE_LABEL[rule] ?? plainLabel(rule)}
                </li>
              ))}
            </ul>
          ) : null}
        </Row>
        <Row label="Apps">
          {connectors.length ? (
            <span className="flex flex-wrap gap-2">
              {connectors.map((c) => (
                <span
                  key={c}
                  className="inline-flex items-center gap-1.5 text-[12.5px]"
                >
                  <ProviderLogo provider={c} size="sm" decorative />
                  {formatVendorLabel(c)}
                </span>
              ))}
            </span>
          ) : (
            <span className="text-muted-foreground">
              {profile
                ? "None allowed yet"
                : missing}
            </span>
          )}
          {patterns.length ? (
            <span className="mt-1 block text-[12px] text-muted-foreground">
              Limited to: {patterns.map(permissionPhrase).join(", ")}
            </span>
          ) : null}
        </Row>
        <Row label="Daily limits">
          {record &&
          (record.maxActionsPerDay != null ||
            record.maxSpendUsdPerDay != null) ? (
            <span className="tabular-nums">
              {[
                record.maxActionsPerDay != null
                  ? `${record.maxActionsPerDay} actions`
                  : null,
                record.maxSpendUsdPerDay != null
                  ? `$${record.maxSpendUsdPerDay} spend`
                  : null,
              ]
                .filter(Boolean)
                .join(" · ")}
              {status?.usageToday ? (
                <span className="text-muted-foreground">
                  {" "}
                  · {status.usageToday.actions} used today
                </span>
              ) : null}
            </span>
          ) : (
            <span className="text-muted-foreground">
              {status ? "No limits set" : missing}
            </span>
          )}
        </Row>
      </dl>
    </section>
  )
}
