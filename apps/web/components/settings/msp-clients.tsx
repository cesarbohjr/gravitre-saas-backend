"use client"

/**
 * Settings › Clients: the MSP partner program.
 *
 * You pay Gravitre the wholesale price for each client and bill them your own
 * price. The difference is your margin. Every figure here comes from
 * /api/msp/program; wholesale amounts are read from the configured Stripe
 * Prices, never invented.
 */
import { SupportReference } from "@/components/gravitre/support-reference"
import { confirmDialog } from "@/components/agents/overlays/confirm"
import { useId, useMemo, useRef, useState, type MouseEvent } from "react"
import Link from "next/link"
import useSWR from "swr"
import { Building2, Download, HandCoins, Plus, Users, Wallet } from "lucide-react"
import { toast } from "@/components/agents/overlays/toast"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { SetError, SetNote, SetPill, SetSkeleton, SetStat, SetTabs } from "@/components/settings/settings-kit"
import { MspClientRelationship } from "@/components/settings/msp-client-relationship"
import { MSP_OVERVIEW_KEY, useMspOverview } from "@/lib/use-msp-overview"
import { organizationsApi } from "@/lib/api"
import { useLinkedWorkspaceLock } from "@/components/gravitre/workspace-link-notice"
import { classifyWriteFailure } from "@/lib/write-outcome"
import { invalidateOrgCache, setSelectedOrgInStorage } from "@/lib/org-context"
import {
  MSP_DOCS_HREF,
  MSP_PLAN_OPTIONS,
  accessLevelLabel,
  billingStateCopy,
  clientStatusLabel,
  formatCents,
  holdCreate,
  mspProgramApi,
  readHeldCreate,
  releaseHeldCreate,
  heldCreateCandidates,
  CREATE_REFUSED_BEFORE_WRITE,
  type HeldCreate,
  parseDollarsToCents,
  type BillingSync,
  type MspClientList,
  type MspClientRow,
  type MspInterval,
  type MspOverview,
  type MspPlanCode,
} from "@/lib/msp-program"

export const MSP_CLIENTS_KEY = "msp:program:clients"

const COLS = "minmax(180px,1.6fr) 110px 120px 90px 110px 110px 120px 110px minmax(150px,auto)"

export function MspClientsContent() {
  // Opened from Gravitre for desktop for another workspace (or before the active one is known): mount no
  // partner-program read, list or write, and show nothing from this workspace, until the person switches with the
  // notice at the top of the page. The reads live in MspClientsForWorkspace, which only mounts once this is false.
  const linkLocked = useLinkedWorkspaceLock()
  if (linkLocked) {
    return (
      <section className="gs-card" style={{ padding: 20 }} data-testid="msp-clients-link-locked">
        <p className="gs-sub" style={{ margin: 0 }}>
          This page was opened for a different workspace than the one you&apos;re viewing. Switch workspace with the
          notice above before joining the partner program or adding clients. Nothing has been changed.
        </p>
      </section>
    )
  }
  return <MspClientsForWorkspace />
}

function MspClientsForWorkspace() {
  const { data: overview, error, isLoading, mutate } = useMspOverview()
  if (error && !overview) return <SetError message="Could not load the partner program." onRetry={() => void mutate()} />
  if (isLoading || !overview) return <SetSkeleton rows={4} label="Loading partner program" />
  if (!overview.is_msp) return <NotPartner overview={overview} onEnrolled={() => void mutate()} />
  if (!overview.can_manage) {
    return (
      <section className="gs-card" style={{ padding: 20 }}>
        <p className="gs-sub" style={{ margin: 0 }}>
          This workspace is a Gravitre partner. Only its owners and admins can add clients and see wholesale billing.
        </p>
      </section>
    )
  }
  return <PartnerClients overview={overview} onOverviewChange={() => void mutate()} />
}

/** The 3-step how / when / where guide. Shown before joining and on an empty client list. */
export function MspHowItWorks() {
  const steps = [
    {
      title: "1. Add a client",
      body: "Create a workspace for them, or link theirs. Their owner has to approve a link.",
    },
    {
      title: "2. Start wholesale billing",
      body: "One subscription covers every active client. Each adds its plan's wholesale price, prorated.",
    },
    {
      title: "3. Bill your client",
      body: "Set your own price here, then invoice them yourself. Download a statement each month.",
    },
  ]
  return (
    <div className="gs-stats" data-review-surface="msp-how-it-works">
      {steps.map((step) => (
        <div key={step.title} className="gs-stat" style={{ flexDirection: "column", gap: 6 }}>
          <b style={{ fontSize: 15 }}>{step.title}</b>
          <span className="gs-sub" style={{ margin: 0 }}>
            {step.body}
          </span>
        </div>
      ))}
    </div>
  )
}

function NotPartner({ overview, onEnrolled }: { overview: MspOverview; onEnrolled: () => void }) {
  const [busy, setBusy] = useState(false)
  async function enroll() {
    setBusy(true)
    try {
      await mspProgramApi.enroll()
      toast.success("You're in the partner program. Add your first client.")
      onEnrolled()
    } catch (err) {
      const failure = classifyWriteFailure(err)
      if (failure.kind === "uncertain") {
        // Joining twice changes nothing on Core, but the answer is unknown: show Core's state, don't assume it.
        toast.error("We couldn't confirm whether you joined. Showing the current state.")
        onEnrolled()
      } else if (failure.kind === "not_sent") {
        toast.error("Nothing was sent, because your workspace or environment changed.")
      } else {
        toast.error(`${(failure.detail || "Gravitre refused this").replace(/[.!?]+$/, "")}. You haven't joined.`)
      }
    } finally {
      setBusy(false)
    }
  }
  return (
    <div style={{ display: "grid", gap: 16 }}>
      <MspClientRelationship />
      <section className="gs-card" style={{ padding: 20, display: "grid", gap: 14 }} data-review-surface="msp-join">
        <div className="gs-card-title">
          <HandCoins size={18} aria-hidden />
          <h3>Resell Gravitre to your clients</h3>
        </div>
        <MspHowItWorks />
        {overview.can_enroll ? (
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button type="button" className="gs-btn dark sm" disabled={busy} onClick={() => void enroll()}>
              Join the partner program
            </button>
            <Link href={MSP_DOCS_HREF} className="gs-btn line sm">
              Read the guide
            </Link>
          </div>
        ) : (
          <p className="gs-sub" style={{ margin: 0 }}>
            {overview.managed_by || overview.pending_request
              ? "A workspace managed by a partner can't become a partner itself. Use a separate workspace for your MSP."
              : "Only the workspace owner can join the partner program."}
          </p>
        )}
      </section>
    </div>
  )
}

/** "2026-12-01" → "Dec 1", read as a calendar day so the time zone can't shift it. */
function shortDay(value: string): string {
  const day = new Date(`${value.slice(0, 10)}T00:00:00Z`)
  return Number.isNaN(day.getTime()) ? value : day.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" })
}

function syncToast(billing: BillingSync | undefined) {
  if (!billing) return
  if (billing.status === "checkout_required") toast.message("Start wholesale billing to cover this client.")
  else if (billing.status === "error") toast.error(billing.message ?? "Billing didn't update. Use Sync billing to retry.")
}

function PartnerClients({ overview, onOverviewChange }: { overview: MspOverview; onOverviewChange: () => void }) {
  const { data, error, isLoading, mutate } = useSWR<MspClientList>(MSP_CLIENTS_KEY, () => mspProgramApi.listClients(), {
    revalidateOnFocus: false,
  })
  const [addOpen, setAddOpen] = useState(false)
  // The dialog opens from page state, not a DialogTrigger, so closing it must hand focus back itself: to the
  // button that opened it, or to the toolbar's Add client when that one is gone (the empty state after a create).
  const addButtonRef = useRef<HTMLButtonElement>(null)
  const addOpenerRef = useRef<HTMLElement | null>(null)
  const openAdd = (event: MouseEvent<HTMLButtonElement>) => {
    addOpenerRef.current = event.currentTarget
    setAddOpen(true)
  }
  const addReturnFocus = () => (addOpenerRef.current?.isConnected ? addOpenerRef.current : addButtonRef.current)
  const [editing, setEditing] = useState<MspClientRow | null>(null)
  const mspOrgId = overview.org.id
  const [held, setHeld] = useState<HeldCreate | null>(() => readHeldCreate(mspOrgId))
  const [busy, setBusy] = useState(false)
  const [wholesaleInterval, setWholesaleInterval] = useState<MspInterval>("month")
  const [period, setPeriod] = useState(() => new Date().toISOString().slice(0, 7))
  const billing = billingStateCopy(overview)
  const clients = data?.clients ?? []
  const totals = data?.totals

  const refresh = async () => {
    await Promise.all([mutate(), onOverviewChange()])
  }

  // Only the person releases a held create. A same-name client in the list is shown as a candidate, never taken as
  // confirmation: nothing ties a listed row to the submission whose answer was lost.
  const candidates = held && data ? heldCreateCandidates(held, data.clients) : []

  function confirmCandidate() {
    if (!held) return
    releaseHeldCreate(mspOrgId)
    setHeld(null)
    toast.success(`Creating clients is available again.`)
  }

  function holdUnconfirmed(name: string) {
    const next = { name, at: new Date().toISOString() }
    holdCreate(mspOrgId, next)
    setHeld(next)
    void refresh()
  }

  async function releaseHeld() {
    if (!held) return
    const ok = await confirmDialog({
      title: `Create ${held.name} again?`,
      description: `Only do this if ${held.name} isn't in Settings › Organizations. If it is there, creating it again makes a second workspace.`,
      confirmLabel: "It isn't there",
    })
    if (!ok) return
    releaseHeldCreate(mspOrgId)
    setHeld(null)
  }

  async function startBilling() {
    setBusy(true)
    try {
      const { url } = await mspProgramApi.startBilling(wholesaleInterval)
      window.location.assign(url)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not start billing")
      setBusy(false)
    }
  }

  async function syncBilling() {
    setBusy(true)
    try {
      const result = await mspProgramApi.syncBilling()
      if (result.status === "error") toast.error(result.message ?? "Billing didn't update")
      else toast.success("Billing is up to date")
      await refresh()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not sync billing")
    } finally {
      setBusy(false)
    }
  }

  async function downloadStatement() {
    try {
      const { blob, filename } = await mspProgramApi.statement(period)
      const href = URL.createObjectURL(blob)
      const a = document.createElement("a")
      a.href = href
      a.download = filename
      a.click()
      URL.revokeObjectURL(href)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not download the statement")
    }
  }

  async function openClient(row: MspClientRow) {
    try {
      await organizationsApi.switch(row.client_org_id)
      setSelectedOrgInStorage({ id: row.client_org_id, name: row.name ?? "Client" })
      invalidateOrgCache()
      // Full page load (not router.push) so cached data from the partner workspace is dropped.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.href = "/home"
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not open this client")
    }
  }

  async function detach(row: MspClientRow) {
    const label = row.name ?? "this workspace"
    const msg =
      row.status === "pending_client_approval"
        ? `Withdraw the request to manage ${label}?`
        : `Stop managing ${label}? You stop paying for it, your people lose any access it gave them, and it moves to a 7-day trial.`
    if (!(await confirmDialog({ title: row.status === "pending_client_approval" ? "Withdraw this request?" : `Stop managing ${label}?`, description: msg, confirmLabel: row.status === "pending_client_approval" ? "Withdraw" : "Stop managing" }))) return
    try {
      await mspProgramApi.detach(row.id)
      toast.success(row.status === "pending_client_approval" ? "Request withdrawn" : `${label} detached`)
      await refresh()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not detach")
    }
  }

  return (
    <div style={{ display: "grid", gap: 16 }} data-review-surface="msp-clients">
            {held ? (
        <div role="alert" data-testid="msp-create-held">
          <SetNote tone="amber">
            <b>We couldn&apos;t confirm whether {held.name} was created.</b> It may already exist as a workspace you own,
            even if it isn&apos;t listed here yet. Check <Link href="/settings/organizations">Settings › Organizations</Link>{" "}
            before creating it again. Creating a client stays paused until you tell us what happened.{" "}
            {candidates.length > 0 ? (
              <span data-testid="msp-create-held-candidate">
                Your list now shows {candidates.length === 1 ? "a client" : `${candidates.length} clients`} named{" "}
                {held.name}, added {new Date(candidates[0].created_at ?? held.at).toLocaleString()}. If that&apos;s the one
                you submitted, confirm it.{" "}
                <button type="button" className="gs-link" onClick={confirmCandidate}>
                  That&apos;s the one
                </button>{" "}
                ·{" "}
              </span>
            ) : null}
            <button type="button" className="gs-link" onClick={() => void refresh()}>
              Check the list again
            </button>{" "}
            ·{" "}
            <button type="button" className="gs-link" onClick={() => void releaseHeld()}>
              It wasn&apos;t created
            </button>
          </SetNote>
        </div>
      ) : null}

      <SetNote tone={billing.tone}>
        <b>{billing.title}.</b> {billing.body}
        {billing.action === "start" && clients.some((c) => c.status === "active") ? (
          <div style={{ marginTop: 8 }}>
            <label className="gs-field" style={{ marginBottom: 8 }}>Wholesale billing frequency
              <select aria-label="Wholesale billing frequency" value={wholesaleInterval} onChange={(event) => setWholesaleInterval(event.target.value as MspInterval)}>
                <option value="month">Monthly</option>
                <option value="year">Annual (billed upfront)</option>
              </select>
            </label>
            {wholesaleInterval === "year" ? (
              <p className="gs-sub">Annual wholesale per client: {MSP_PLAN_OPTIONS.map(({ code, name }) => {
                const quote = overview.wholesale.annual_prices?.[code]
                return `${name}: ${quote ? formatCents(quote.annual_cents, quote.currency) : "Not available yet"}`
              }).join(" · ")}. Billed upfront.</p>
            ) : null}
            <button type="button" className="gs-btn dark sm" disabled={busy} onClick={() => void startBilling()}>
              Start wholesale billing
            </button>
          </div>
        ) : null}
      </SetNote>

      <div className="gs-stats">
        <SetStat icon={Users} label="Active clients" value={totals ? totals.active_clients : null} />
        <SetStat
          icon={Wallet}
          label="You pay Gravitre"
          value={totals ? formatCents(totals.wholesale_monthly_cents) : null}
          hint="per month, wholesale"
        />
        <SetStat
          icon={Building2}
          label="You bill clients"
          value={totals ? formatCents(totals.resale_monthly_cents) : null}
          hint="per month, your prices"
        />
        <SetStat
          icon={HandCoins}
          tone="green"
          label="Your margin"
          value={totals ? formatCents(totals.margin_monthly_cents) : null}
          hint={totals && !totals.complete ? "Set a price for every client to see the full margin" : "per month"}
        />
      </div>

      <section className="gs-card clip">
        <div className="gs-toolbar">
          <button ref={addButtonRef} type="button" className="gs-btn dark sm" onClick={openAdd}>
            <Plus size={15} aria-hidden />
            Add client
          </button>
          <span style={{ flex: 1 }} />
          <label className="gs-field" style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <span>Statement</span>
            <input
              type="month"
              aria-label="Statement month"
              value={period}
              onChange={(event) => setPeriod(event.target.value)}
              style={{ minHeight: 36, width: 160 }}
            />
          </label>
          <button type="button" className="gs-btn line sm" onClick={() => void downloadStatement()}>
            <Download size={15} aria-hidden />
            Download CSV
          </button>
          {overview.billing_account?.status === "active" || overview.billing_account?.status === "trialing" ? (
            <button type="button" className="gs-btn text sm" disabled={busy} onClick={() => void syncBilling()}>
              Sync billing
            </button>
          ) : null}
        </div>

        {error && !data ? (
          <SetError message="Could not load your clients." onRetry={() => void mutate()} />
        ) : isLoading && !data ? (
          <SetSkeleton rows={3} label="Loading clients" />
        ) : clients.length === 0 ? (
          <div className="gs-empty" style={{ display: "grid", gap: 14 }}>
            <b>No clients yet</b>
            
            <MspHowItWorks />
            <div>
              <button type="button" className="gs-btn dark sm" onClick={openAdd}>
                <Plus size={15} aria-hidden />
                Add your first client
              </button>
            </div>
          </div>
        ) : (
          <div className="gs-scroll-x">
            <div className="gs-tbl stack" role="table" aria-label="Clients" style={{ ["--cols" as string]: COLS, minWidth: 1100 }}>
              <div className="gs-tr head" role="row">
                {["Client", "Plan", "Status", "Members", "AI credits", "Health", "Wholesale", "Your price", "Margin"].map((h) => (
                  <div key={h} className="gs-th" role="columnheader">
                    {h}
                  </div>
                ))}
              </div>
              {clients.map((row) => (
                <ClientRow
                  key={row.id}
                  row={row}
                  onOpen={() => void openClient(row)}
                  onEdit={() => setEditing(row)}
                  onDetach={() => void detach(row)}
                />
              ))}
              {totals ? (
                <div className="gs-row" role="row" style={{ fontWeight: 600 }}>
                  <div className="gs-td" role="cell">
                    Total ({totals.active_clients} active)
                  </div>
                  <div className="gs-td" role="cell" />
                  <div className="gs-td" role="cell" />
                  <div className="gs-td" role="cell" />
                  <div className="gs-td" role="cell" />
                  <div className="gs-td" role="cell" />
                  <div className="gs-td" role="cell">
                    {formatCents(totals.wholesale_monthly_cents)}
                  </div>
                  <div className="gs-td" role="cell">
                    {formatCents(totals.resale_monthly_cents)}
                  </div>
                  <div className="gs-td" role="cell">
                    {formatCents(totals.margin_monthly_cents)}
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        )}
        {clients.some((row) => row.attachment_verified === false) ? (
          <div className="gs-foot" role="status">
            Some client links need review and aren’t in the totals. Check the workspace before you detach or link it again.
          </div>
        ) : null}
        {data?.truncated ? (
          <div className="gs-foot">Showing your first {clients.length} clients.</div>
        ) : null}
      </section>

      <p className="orgs-docs gs-sub">
        Usage is for {data ? `${shortDay(data.period.start)} to ${shortDay(data.period.end)}` : "this month"}.{" "}
        <Link href={MSP_DOCS_HREF} className="gs-link">
          How the partner program works
        </Link>
      </p>

      <AddClientDialog
        open={addOpen}
        onOpenChange={setAddOpen}
        returnFocus={addReturnFocus}
        overview={overview}
        held={held}
        onUnconfirmed={holdUnconfirmed}
        onAdded={async (billingResult) => {
          syncToast(billingResult)
          await refresh()
        }}
      />
      <EditClientDialog row={editing} onClose={() => setEditing(null)} onSaved={refresh} />
    </div>
  )
}

function ClientRow({
  row,
  onOpen,
  onEdit,
  onDetach,
}: {
  row: MspClientRow
  onOpen: () => void
  onEdit: () => void
  onDetach: () => void
}) {
  const pending = row.status === "pending_client_approval"
  const attachmentHeld = row.attachment_verified === false
  const notShared = <span className="gs-sub">Not shared</span>
  return (
    <div className="gs-row" role="row" data-client-id={row.id}>
      <div className="gs-td" role="cell">
        <div className="t">{row.name ?? "Unnamed workspace"}</div>
        {row.name ? null : <SupportReference ids={{ Workspace: row.client_org_id }} />}
        <div className="s">
          {attachmentHeld ? "We couldn’t confirm this link" : pending ? "Their owner needs to approve" : `${accessLevelLabel(row.access_level)}${row.origin === "created" ? " · created by you" : ""}`}
        </div>
        <div style={{ display: "flex", gap: 6, marginTop: 6, flexWrap: "wrap" }}>
          {row.can_open && !attachmentHeld ? (
            <button type="button" className="gs-btn green sm" onClick={onOpen}>
              Open
            </button>
          ) : null}
          {!pending && !attachmentHeld ? (
            <button type="button" className="gs-btn line sm" onClick={onEdit}>
              Edit
            </button>
          ) : null}
          <button type="button" className="gs-btn text sm" onClick={onDetach}>
            {pending ? "Withdraw" : "Detach"}
          </button>
        </div>
      </div>
      <div className="gs-td" role="cell">
        <span className="gs-chip">{row.plan_name}</span>
      </div>
      <div className="gs-td" role="cell">
        <SetPill tone={attachmentHeld ? "amber" : row.status === "active" ? "green" : row.status === "detached" ? "neutral" : "amber"}>
          {attachmentHeld ? "Link needs review" : clientStatusLabel(row.status)}
        </SetPill>
      </div>
      <div className="gs-td" role="cell">
        {pending ? "" : row.members ?? notShared}
      </div>
      <div className="gs-td" role="cell">
        {pending ? "" : row.usage ? (row.usage.ai_credits ?? 0).toLocaleString() : notShared}
      </div>
      <div className="gs-td" role="cell">
        {pending ? (
          ""
        ) : row.health ? (
          <SetPill tone={row.health.label === "healthy" ? "green" : "red"} dot>
            {row.health.label === "healthy" ? "Healthy" : "Needs attention"}
          </SetPill>
        ) : (
          notShared
        )}
      </div>
      <div className="gs-td" role="cell">
        {formatCents(row.wholesale_monthly_cents) ?? <span className="gs-sub">Not available</span>}
      </div>
      <div className="gs-td" role="cell">
        {row.resale_price_cents === null ? (
          <button type="button" className="gs-link" onClick={onEdit} disabled={pending || attachmentHeld}>
            Set price
          </button>
        ) : (
          <>
            {formatCents(row.resale_price_cents, row.resale_currency)}
            <span className="gs-sub">/{row.resale_interval === "year" ? "yr" : "mo"}</span>
          </>
        )}
      </div>
      <div className="gs-td" role="cell">
        {formatCents(row.margin_monthly_cents) ?? <span className="gs-sub">-</span>}
      </div>
    </div>
  )
}

type AddMode = "create" | "link"

function PriceFields({
  price,
  setPrice,
  billedEvery,
  setBilledEvery,
  plan,
  setPlan,
  overview,
}: {
  price: string
  setPrice: (v: string) => void
  billedEvery: MspInterval
  setBilledEvery: (v: MspInterval) => void
  plan: MspPlanCode
  setPlan: (v: MspPlanCode) => void
  overview: Pick<MspOverview, "wholesale">
}) {
  const wholesale = overview.wholesale.prices?.[plan]
  const priceHintId = useId()
  const priceInvalid = price.trim() !== "" && parseDollarsToCents(price) === null
  return (
    <div className="gv-set">
      <div className="gs-grid-fields">
        <label className="gs-field">
          Plan
          <select value={plan} onChange={(event) => setPlan(event.target.value as MspPlanCode)}>
            {MSP_PLAN_OPTIONS.map((option) => (
              <option key={option.code} value={option.code}>
                {option.name}
              </option>
            ))}
          </select>
          <span className="hint">
            {wholesale ? `You pay ${formatCents(wholesale.monthly_cents, wholesale.currency)} a month wholesale.` : "Wholesale price not available yet."}
          </span>
        </label>
        <label className="gs-field">
          Your price to the client
          <input
            inputMode="decimal"
            placeholder="e.g. 199"
            value={price}
            aria-invalid={priceInvalid || undefined}
            aria-describedby={priceHintId}
            onChange={(event) => setPrice(event.target.value)}
          />
          {priceInvalid ? (
            <span id={priceHintId} className="hint" role="alert" style={{ color: "var(--gs-red-ink)" }}>
              Enter the price as a number, like 199 or 199.50
            </span>
          ) : (
            <span id={priceHintId} className="hint">
              In US dollars. Optional, you can set it later.
            </span>
          )}
        </label>
        <label className="gs-field">
          Billed
          <select value={billedEvery} onChange={(event) => setBilledEvery(event.target.value as MspInterval)}>
            <option value="month">Monthly</option>
            <option value="year">Yearly</option>
          </select>
        </label>
      </div>
    </div>
  )
}

function AddClientDialog({
  open,
  onOpenChange,
  returnFocus,
  overview,
  held,
  onUnconfirmed,
  onAdded,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Where focus goes when the dialog closes (Escape, Cancel, Close, or after a create). */
  returnFocus: () => HTMLElement | null
  overview: MspOverview
  /** A create whose answer never arrived. Creating stays paused while it's held. */
  held: HeldCreate | null
  onUnconfirmed: (name: string) => void
  onAdded: (billing?: BillingSync) => Promise<void>
}) {
  const [mode, setMode] = useState<AddMode>("create")
  const [name, setName] = useState("")
  const [workspaceId, setWorkspaceId] = useState("")
  const [plan, setPlan] = useState<MspPlanCode>("control")
  const [price, setPrice] = useState("")
  const [billedEvery, setBilledEvery] = useState<MspInterval>("month")
  const [busy, setBusy] = useState(false)
  // Synchronous guard: Create stays focusable while a request is out (so focus isn't dropped), and a second
  // Enter or click before the answer must never send a second create.
  const inFlight = useRef(false)
  const cents = useMemo(() => parseDollarsToCents(price), [price])
  const priceInvalid = price.trim() !== "" && cents === null

  async function submit() {
    if (inFlight.current) return
    if (priceInvalid) {
      toast.error("Enter the price as a number, like 199 or 199.50")
      return
    }
    inFlight.current = true
    setBusy(true)
    try {
      if (mode === "create") {
        const out = await mspProgramApi.createClient({ name: name.trim(), plan_code: plan, resale_price_cents: cents, resale_interval: billedEvery })
        toast.success(`${out.client.name} is ready. Invite their team from Organizations.`)
        await onAdded(out.billing)
      } else {
        await mspProgramApi.linkClient({ client_org_id: workspaceId.trim(), plan_code: plan, resale_price_cents: cents, resale_interval: billedEvery })
        toast.success("Request sent. Their owner sees it in Settings › Organizations.")
        await onAdded()
      }
      setName("")
      setWorkspaceId("")
      setPrice("")
      onOpenChange(false)
    } catch (err) {
      const failure = classifyWriteFailure(err)
      const reason = failure.detail ? ` ${failure.detail.replace(/[.!?]+$/, "")}.` : ""
      if (failure.kind === "not_sent") {
        toast.error("Nothing was sent, because your workspace or environment changed.")
      } else if (mode === "create") {
        if (failure.kind === "refused" && failure.status !== undefined && CREATE_REFUSED_BEFORE_WRITE.has(failure.status)) {
          // Core refuses these before it creates anything (see CREATE_REFUSED_BEFORE_WRITE).
          toast.error(`${reason.trim() || "Gravitre refused this."} Nothing was created.`)
        } else {
          // Any other answer, or none, may leave a workspace behind. Never retried here: the page holds Create until
          // the person reconciles it.
          onUnconfirmed(name.trim())
          setName("")
          setPrice("")
          onOpenChange(false)
        }
      } else if (failure.kind === "uncertain") {
        toast.error("We couldn't confirm whether the request was sent. Check the client list before sending it again.")
        await onAdded()
      } else if (failure.kind === "existing") {
        toast.error(`${reason.trim() || "This client already exists."} Check the client list.`)
      } else {
        toast.error(`${reason.trim() || "Gravitre refused this."} No request was sent.`)
      }
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }

  const createPaused = mode === "create" && held !== null
  const ready = mode === "create" ? name.trim().length > 0 && !createPaused : /^[0-9a-f-]{36}$/i.test(workspaceId.trim())
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="sm:max-w-lg"
        onCloseAutoFocus={(event) => {
          const target = returnFocus()
          if (!target) return
          event.preventDefault()
          target.focus()
        }}
      >
        <DialogHeader>
          <DialogTitle>Add a client</DialogTitle>
          <DialogDescription>
            {mode === "create"
              ? "A new workspace you own. Invite the client's people to it like any workspace."
              : "Their owner gets a request to approve and chooses what your team can see."}
          </DialogDescription>
        </DialogHeader>
        <div className="gv-set" style={{ display: "grid", gap: 14 }}>
          <SetTabs<AddMode>
            label="How to add"
            value={mode}
            onChange={setMode}
            options={[
              { id: "create", label: "Create a client workspace" },
              { id: "link", label: "Link an existing workspace" },
            ]}
          />
          {mode === "create" ? (
            <label className="gs-field">
              Client name
              <input value={name} placeholder="Northwind Dental" onChange={(event) => setName(event.target.value)} />
              {createPaused ? (
                <span className="hint" role="status">
                  Paused: we couldn&apos;t confirm whether {held?.name} was created. Check the note on the Clients page first.
                </span>
              ) : null}
            </label>
          ) : (
            <label className="gs-field">
              Their workspace ID
              <input className="gs-mono" value={workspaceId} placeholder="00000000-0000-0000-0000-000000000000" onChange={(event) => setWorkspaceId(event.target.value)} />
              <span className="hint">Their owner finds it in Settings › Organizations under the workspace name.</span>
            </label>
          )}
          <PriceFields price={price} setPrice={setPrice} billedEvery={billedEvery} setBilledEvery={setBilledEvery} plan={plan} setPlan={setPlan} overview={overview} />
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            type="button"
            className="aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
            disabled={!ready || priceInvalid}
            aria-disabled={busy || undefined}
            onClick={() => void submit()}
          >
            {mode === "create" ? "Create workspace" : "Send request"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function EditClientDialog({ row, onClose, onSaved }: { row: MspClientRow | null; onClose: () => void; onSaved: () => Promise<void> }) {
  const { data: overview } = useSWR<MspOverview>(MSP_OVERVIEW_KEY)
  const [plan, setPlan] = useState<MspPlanCode>("control")
  const [price, setPrice] = useState("")
  const [billedEvery, setBilledEvery] = useState<MspInterval>("month")
  const [busy, setBusy] = useState(false)
  const [loadedFor, setLoadedFor] = useState<string | null>(null)
  if (row && loadedFor !== row.id) {
    setLoadedFor(row.id)
    setPlan(row.plan_code)
    setPrice(row.resale_price_cents === null ? "" : String(row.resale_price_cents / 100))
    setBilledEvery(row.resale_interval)
  }
  const cents = parseDollarsToCents(price)
  const invalid = price.trim() !== "" && cents === null

  async function save() {
    if (!row) return
    setBusy(true)
    try {
      const out = await mspProgramApi.updateClient(row.id, {
        plan_code: plan,
        resale_interval: billedEvery,
        ...(cents === null ? { clear_resale_price: true } : { resale_price_cents: cents }),
      })
      syncToast(out.billing)
      toast.success("Saved")
      await onSaved()
      onClose()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not save")
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={Boolean(row)} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Edit {row?.name ?? "client"}</DialogTitle>
          <DialogDescription>
            Changing the plan changes what you pay Gravitre for this client, prorated, and what the client can use.
          </DialogDescription>
        </DialogHeader>
        <PriceFields
          price={price}
          setPrice={setPrice}
          billedEvery={billedEvery}
          setBilledEvery={setBilledEvery}
          plan={plan}
          setPlan={setPlan}
          overview={overview ?? { wholesale: { status: "not_configured", stripe_configured: false, configured_tiers: [], message: null } }}
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="button" disabled={busy || invalid} onClick={() => void save()}>
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
