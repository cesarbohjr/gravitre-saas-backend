"use client"

/**
 * Visual harness: every mock account deletion request state with synthetic data.
 * No network I/O, nothing recorded, nothing deleted (founder directive 7665552214).
 */
import { AccountDeletionRequestCard } from "@/components/gravitre/account/account-deletion-request-card"
import type { AccountDeletionRequestState } from "@/lib/account-deletion-request"

const REQUEST = { request_id: "req_mock_0001", created_at: "2026-12-13T18:30:00Z" }
const SOLE_ADMIN = [
  { id: "ws_mock_a", name: "Northwind Ops", member_count: 4 },
  { id: "ws_mock_b", name: "Harbor Studio", member_count: 1 },
]
const STATES: AccountDeletionRequestState[] = ["confirm", "handover", "received", "open", "unconfirmed", "refused", "signed_out"]

export function AccountRequestHarness() {
  return (
    <main className="min-h-screen bg-background p-6">
      <div className="flex flex-wrap gap-6">
        {STATES.map((state) => (
          <div key={state} data-harness-state={state}>
            <AccountDeletionRequestCard
              state={state}
              request={REQUEST}
              soleAdminWorkspaces={SOLE_ADMIN}
              timeZone="America/Vancouver"
            />
          </div>
        ))}
      </div>
    </main>
  )
}
