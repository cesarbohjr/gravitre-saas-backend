"use client"

import { useEffect, useMemo } from "react"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { normalizeEnvironment } from "@/lib/environment-context"
import { useWorkspaceIdentity } from "@/components/gravitre/workspace-switcher"

/**
 * Links opened from Gravitre for desktop carry the workspace they were made in (`ws`, `env`).
 * When this browser is in another workspace, say so and let the person choose to switch: a link
 * never switches workspace on its own, and only a workspace they belong to is offered. Core still
 * decides what each request may see.
 */
export function WorkspaceLinkNotice() {
  const params = useSearchParams()
  // Most pages have no tag: don't look up workspaces for them.
  return params.get("ws")?.trim() ? <TaggedLinkNotice /> : null
}

/** True when this page was opened with a link for a workspace (`ws`, `env`) and that workspace isn't the active one. */
function linkMismatch(wantOrg: string | null, wantEnv: string | null, orgId: string | null, environment: string): boolean {
  if (!wantOrg) return false
  return !(wantOrg === orgId && (!wantEnv || wantEnv === environment))
}

/**
 * For pages that write. True while a link from Gravitre for desktop names a workspace other than the active one,
 * including while the active workspace isn't known yet. Such a page must not offer a write until it is false:
 * the person switches with the notice above, or opens the page without the link.
 */
export function useLinkedWorkspaceLock(): boolean {
  const params = useSearchParams()
  const wantOrg = params.get("ws")?.trim() || null
  const wantEnv = params.get("env") ? normalizeEnvironment(params.get("env")) : null
  const { orgId, environment } = useWorkspaceIdentity()
  return linkMismatch(wantOrg, wantEnv, orgId, environment)
}

function TaggedLinkNotice() {
  const params = useSearchParams()
  const pathname = usePathname()
  const router = useRouter()
  const { orgId, environment, memberOrgs, isSwitchingOrg, switchOrg, selectEnvironment } = useWorkspaceIdentity()
  const wantOrg = params.get("ws")?.trim() || null
  const wantEnv = params.get("env") ? normalizeEnvironment(params.get("env")) : null
  const target = useMemo(() => memberOrgs.find((o) => o.id === wantOrg) ?? null, [memberOrgs, wantOrg])

  const matches = Boolean(wantOrg) && !linkMismatch(wantOrg, wantEnv, orgId, environment)

  // Once the link's workspace is the active one, drop the tags so they aren't copied or shared on.
  useEffect(() => {
    if (!matches) return
    const next = new URLSearchParams(params.toString())
    next.delete("ws")
    next.delete("env")
    const query = next.toString()
    router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false })
  }, [matches, params, pathname, router])

  if (!wantOrg || !orgId || matches) return null

  const sameOrg = wantOrg === orgId
  // Memberships load after the page; until then, don't claim the person isn't a member.
  const membershipKnown = memberOrgs.length > 0
  const envLabel = wantEnv === "staging" ? "Staging" : "Production"
  const switchTo = () => {
    if (wantEnv && wantEnv !== environment) selectEnvironment(wantEnv)
    // Switching org reloads the page; the tags stay on the URL so this check passes afterwards.
    if (!sameOrg && target) void switchOrg(target.id, target.name)
  }

  return (
    <div
      role="status"
      data-testid="workspace-link-notice"
      style={{
        display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12, margin: "12px 16px 0", padding: "10px 14px",
        borderRadius: 10, border: "1px solid var(--g-border-subtle)", background: "var(--g-surface-2)",
        color: "var(--g-text-primary)", fontSize: 13.5, lineHeight: 1.5,
      }}
    >
      <p style={{ flex: "1 1 280px", margin: 0 }}>
        {sameOrg
          ? `This link was opened from Gravitre for desktop for ${envLabel}. You're viewing ${environment === "staging" ? "Staging" : "Production"}, so what's shown here may not match it.`
          : target
            ? `This link was opened from Gravitre for desktop for ${target.name}. You're viewing a different workspace, so what's shown here isn't from that link.`
            : membershipKnown
              ? "This link was opened from Gravitre for desktop for a workspace you aren't a member of here. Nothing from that workspace is shown."
              : "This link was opened from Gravitre for desktop for another workspace. You're viewing a different one, so what's shown here isn't from that link."}
      </p>
      {sameOrg || target ? (
        <button type="button" className="gv-btn" onClick={switchTo} disabled={isSwitchingOrg}>
          {isSwitchingOrg ? "Switching…" : `Switch to ${sameOrg ? envLabel : target?.name}`}
        </button>
      ) : null}
    </div>
  )
}
