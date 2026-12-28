"use client"

import useSWR from "swr"
import { fetcher } from "@/lib/fetcher"
import { plainLabel } from "@/lib/display-names"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"

const CRM_STATUS: Record<string, string> = { quarantine: "On hold", review: "Needs review", eligible: "Ready for CRM" }

type Prospect = {
  id: string
  full_name: string | null
  role_title: string | null
  email: string | null
  email_status: string
  crm_status: string
  verification_provider: string | null
}
type Response = { items: Prospect[]; crmWriteEnabled: boolean; outreachEnabled: boolean }

export function ProspectingReviewQueue({ scope, workspaceKey }: { scope?: RequestWorkspaceScope; workspaceKey: string }) {
  const { data, error, isLoading } = useSWR<Response>(
    scope ? ["/api/plays/qualified-prospecting/reviews", workspaceKey] as const : null,
    ([url]: readonly [string, string]) => fetcher(url, { workspaceScope: scope }),
    { keepPreviousData: false },
  )
  return (
    <section className="rounded-[12px] border border-divide bg-[color:var(--g-surface-1)] p-4" aria-label="Prospect review queue">
      <h2 className="text-[15px] font-semibold">Prospects awaiting review</h2>
      <p className="mt-1 text-xs text-muted-foreground">
        A valid email address is not consent to market to someone. CRM import and email sending are off.
      </p>
      {isLoading && <p className="mt-4 text-sm">Loading prospects…</p>}
      {error && <p role="alert" className="mt-4 text-sm text-destructive">Could not load prospects. Refresh to try again.</p>}
      {!error && data && data.items.length === 0 && <p className="mt-4 text-sm text-muted-foreground">No prospects yet. Connect your contact data apps to start.</p>}
      {!error && data && data.items.length > 0 && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead><tr className="border-b border-divide"><th className="p-2">Contact</th><th className="p-2">Email</th><th className="p-2">Email check</th><th className="p-2">Review</th></tr></thead>
            <tbody>{data.items.map(item => (
              <tr className="border-b border-divide" key={item.id}>
                <td className="p-2">{item.full_name || "Name not confirmed"}<div className="text-muted-foreground">{item.role_title || "Role not confirmed"}</div></td>
                <td className="p-2">{item.email || "No email"}</td>
                <td className="p-2">{item.email_status === "unknown" ? "Not checked" : plainLabel(item.email_status, "Not checked")}</td>
                <td className="p-2">{CRM_STATUS[item.crm_status] ?? plainLabel(item.crm_status, "Needs review")}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  )
}
