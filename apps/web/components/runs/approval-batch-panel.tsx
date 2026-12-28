"use client"

import { useMemo, useState } from "react"
import { formatStatusLabel } from "@/components/gravitre/status-badge"
import { StatusChip } from "@/components/gravitre/visual"
import { looksLikeCode, plainLabel } from "@/lib/display-names"
import { Button } from "@/components/ui/button"
import { CheckCircle, Loader2, XCircle } from "lucide-react"
import type { ApprovalBatchItemView, ApprovalBatchView } from "@/types/api"

type ItemDecision = "approved" | "rejected"

interface ApprovalBatchPanelProps {
  batch: ApprovalBatchView
  disabled?: boolean
  /**
   * Approve only is unavailable (for example, the exact writes it would seal aren't readable).
   * Reject stays usable, and a batch whose every decision is a rejection can still be submitted.
   */
  approveDisabled?: boolean
  /** id of the element that says why Approve is unavailable. */
  approveDisabledReasonId?: string
  isSubmitting?: boolean
  onSubmit: (decisions: Array<{ itemKey: string; decision: ItemDecision; comment?: string }>) => Promise<void>
}

export function ApprovalBatchPanel({
  batch,
  disabled,
  approveDisabled,
  approveDisabledReasonId,
  isSubmitting,
  onSubmit,
}: ApprovalBatchPanelProps) {
  const pendingItems = useMemo(
    () => batch.items.filter((item) => item.status === "pending"),
    [batch.items],
  )
  const [decisions, setDecisions] = useState<Record<string, ItemDecision>>({})

  const setDecision = (itemKey: string, decision: ItemDecision) => {
    setDecisions((current) => ({ ...current, [itemKey]: decision }))
  }

  const handleSubmit = async () => {
    const payload = pendingItems
      .map((item) => {
        const decision = decisions[item.itemKey]
        if (!decision) return null
        return { itemKey: item.itemKey, decision }
      })
      .filter(Boolean) as Array<{ itemKey: string; decision: ItemDecision }>
    if (payload.length !== pendingItems.length) return
    if (approveDisabled && payload.some((entry) => entry.decision === "approved")) return
    await onSubmit(payload)
    setDecisions({})
  }

  const allDecided = pendingItems.every((item) => decisions[item.itemKey])
  // An approval chosen before Approve became unavailable must not be submitted.
  const approvalBlocked = Boolean(approveDisabled) && pendingItems.some((item) => decisions[item.itemKey] === "approved")

  return (
    <div className="mb-4 space-y-3 rounded-[var(--np-radius-md)] border border-divide bg-[color:var(--g-surface-2)] p-3">
      <p className="text-xs font-medium text-muted-foreground">
        {batch.items.length} {batch.items.length === 1 ? "item" : "items"} to decide
      </p>
      <ul className="space-y-2">
        {batch.items.map((item) => (
          <BatchItemRow
            key={item.itemKey}
            item={item}
            decision={decisions[item.itemKey]}
            disabled={disabled || isSubmitting || item.status !== "pending"}
            approveDisabled={approveDisabled}
            approveDisabledReasonId={approveDisabledReasonId}
            onDecision={setDecision}
          />
        ))}
      </ul>
      {pendingItems.length > 0 && (
        <Button
          size="sm"
          className="h-8"
          disabled={disabled || isSubmitting || !allDecided || approvalBlocked}
          aria-describedby={approvalBlocked ? approveDisabledReasonId : undefined}
          onClick={() => void handleSubmit()}
        >
          {isSubmitting ? <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" /> : null}
          Save decisions
        </Button>
      )}
    </div>
  )
}

function BatchItemRow({
  item,
  decision,
  disabled,
  approveDisabled,
  approveDisabledReasonId,
  onDecision,
}: {
  item: ApprovalBatchItemView
  decision?: ItemDecision
  disabled?: boolean
  approveDisabled?: boolean
  approveDisabledReasonId?: string
  onDecision: (itemKey: string, decision: ItemDecision) => void
}) {
  const statusLabel =
    item.status === "pending" ? (decision ? decision : "pending") : item.status

  return (
    <li className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--np-radius-md)] border border-divide px-3 py-2">
      <div>
        <p className="text-sm font-medium text-foreground [overflow-wrap:anywhere]">{looksLikeCode(item.label) ? plainLabel(item.label, "Item") : item.label}</p>
      </div>
      <div className="flex items-center gap-2">
        {item.status !== "pending" ? (
          <StatusChip status={String(statusLabel)}>
            {formatStatusLabel(String(statusLabel))}
          </StatusChip>
        ) : (
          <>
            {decision ? (
              <StatusChip status={decision}>{formatStatusLabel(decision)}</StatusChip>
            ) : null}
            <Button
              type="button"
              size="sm"
              variant={decision === "approved" ? "default" : "outline"}
              className="h-7 gap-1 px-2"
              disabled={disabled || approveDisabled}
              aria-describedby={approveDisabled ? approveDisabledReasonId : undefined}
              onClick={() => onDecision(item.itemKey, "approved")}
            >
              <CheckCircle className="h-3.5 w-3.5" />
              Approve
            </Button>
            <Button
              type="button"
              size="sm"
              variant={decision === "rejected" ? "destructive" : "outline"}
              className="h-7 gap-1 px-2"
              disabled={disabled}
              onClick={() => onDecision(item.itemKey, "rejected")}
            >
              <XCircle className="h-3.5 w-3.5" />
              Reject
            </Button>
          </>
        )}
      </div>
    </li>
  )
}
