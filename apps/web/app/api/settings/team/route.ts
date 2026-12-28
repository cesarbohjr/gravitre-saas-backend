import { NextRequest, NextResponse } from "next/server"
import { createSupabaseRouteClient, resolveOrgId } from "@/lib/supabase/server"
import { ensureDemoDataForOrg } from "@/lib/supabase/demo-bootstrap"
import { callFastApiAsCaller, proxyToFastApi } from "@/lib/backend-proxy"
import { camelToSnake, snakeToCamel } from "@/lib/supabase/transforms"

function normalizeUserRole(role: unknown): "owner" | "admin" | "member" | "viewer" {
  const value = String(role ?? "member").trim().toLowerCase()
  if (value === "owner") return "owner"
  if (value === "admin") return "admin"
  if (value === "viewer") return "viewer"
  return "member"
}

const CUSTOM_ROLE_KEY = /^[a-z][a-z0-9_]{0,39}$/

/** Membership role as stored: a built in role or a custom role key from Trust & Safety > Role permissions. */
function membershipRole(role: unknown): string {
  const value = String(role ?? "member").trim().toLowerCase()
  return CUSTOM_ROLE_KEY.test(value) ? value : "member"
}

/** Core's member list, as this caller may see it: emails only for people who manage invitations, or their own. */
async function listMembers(request: NextRequest, orgId: string) {
  const listed = await callFastApiAsCaller(
    request, `/api/organizations/${encodeURIComponent(orgId)}/members`, "GET", null, orgId,
  )
  const members = (listed.payload as { members?: Record<string, string | null>[] } | null)?.members
  return listed.ok && Array.isArray(members) ? { members } : { status: listed.ok ? 502 : listed.status }
}

/** The users row id for an email. Signed-in callers can't read emails from the database, so Core's list answers. */
async function memberIdByEmail(request: NextRequest, orgId: string, email: string) {
  const listed = await listMembers(request, orgId)
  return listed.members?.find((member) => member.email?.trim().toLowerCase() === email)?.id ?? null
}

export async function GET(request: NextRequest) {
  try {
    const supabase = createSupabaseRouteClient(request)
    const orgId = await resolveOrgId(supabase, request)
    if (!orgId) {
      return NextResponse.json({ error: "Organization context required" }, { status: 403 })
    }
    await ensureDemoDataForOrg(supabase, orgId)

    // Core lists the members. Under the caller's own database access each person can read only their own membership.
    const { members, status } = await listMembers(request, orgId)
    if (!members) return NextResponse.json({ error: "Could not load team members" }, { status })

    const team = members.map((member) => ({
      // public.users.id, so PATCH/DELETE against /api/settings/team keep working.
      id: member.id,
      orgId,
      userId: member.user_id,
      role: membershipRole(member.role),
      createdAt: member.created_at ?? null,
      email: member.email ?? null,
      name: member.full_name ?? null,
      full_name: member.full_name ?? null,
      avatar_url: member.avatar_url ?? null,
      job_title: member.job_title ?? null,
      department: member.department ?? null,
    }))

    return NextResponse.json({ team })
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unknown error" },
      { status: 500 }
    )
  }
}

export async function POST(request: NextRequest) {
  try {
    const supabase = createSupabaseRouteClient(request)
    const orgId = await resolveOrgId(supabase, request)
    if (!orgId) {
      return NextResponse.json({ error: "Organization context required" }, { status: 403 })
    }
    return proxyToFastApi(request, `/api/organizations/${encodeURIComponent(orgId)}/members/invite`)
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unknown error" },
      { status: 500 }
    )
  }
}

export async function PATCH(request: NextRequest) {
  try {
    const supabase = createSupabaseRouteClient(request)
    const orgId = await resolveOrgId(supabase, request)
    if (!orgId) {
      return NextResponse.json({ error: "Organization context required" }, { status: 403 })
    }
    await ensureDemoDataForOrg(supabase, orgId)

    const body = await request.json().catch(() => ({}))
    const snake = camelToSnake(body as Record<string, unknown>)
    let id = snake.id ? String(snake.id) : null
    const email = snake.email ? String(snake.email).trim().toLowerCase() : null

    if (!id && !email) {
      return NextResponse.json({ error: "id or email is required" }, { status: 400 })
    }

    const updates: Record<string, unknown> = {}
    // public.users.role is a display copy limited to the built in roles; the
    // membership (changed by the backend below) can hold a custom role.
    const requestedRole = snake.role !== undefined ? membershipRole(snake.role) : null
    if (requestedRole !== null) updates.role = normalizeUserRole(requestedRole)
    if (snake.full_name !== undefined || snake.name !== undefined) {
      updates.full_name = String(snake.full_name ?? snake.name ?? "").trim() || null
    }
    if (snake.status !== undefined) {
      updates.status = String(snake.status ?? "active")
    }

    if (Object.keys(updates).length === 0) {
      return NextResponse.json({ error: "No updatable fields provided" }, { status: 400 })
    }
    if (!id && email) id = await memberIdByEmail(request, orgId, email)
    if (!id) return NextResponse.json({ error: "Member not found" }, { status: 404 })

    // Role changes are an admin action. The membership row is the source of
    // truth for permissions, so it is changed by the backend (admin check, last
    // admin guard, audit) before the display copy in public.users is touched.
    // Members used to be able to promote themselves here.
    if (updates.role !== undefined) {
      const { data: authData } = await supabase.auth.getUser()
      const callerId = authData.user?.id
      if (!callerId) {
        return NextResponse.json({ error: "Authentication required" }, { status: 401 })
      }
      const { data: callerMembership } = await supabase
        .from("organization_members")
        .select("role")
        .eq("org_id", orgId)
        .eq("user_id", callerId)
        .maybeSingle()
      const callerRole = String(callerMembership?.role ?? "").toLowerCase()
      if (callerRole !== "owner" && callerRole !== "admin") {
        return NextResponse.json({ error: "Only an org admin can change roles" }, { status: 403 })
      }
      if (requestedRole === "owner") {
        return NextResponse.json({ error: "Ownership cannot be assigned here" }, { status: 400 })
      }

      const { data: targetUser } = await supabase.from("users").select("auth_user_id").eq("org_id", orgId).eq("id", id).maybeSingle()
      if (!targetUser?.auth_user_id) {
        return NextResponse.json({ error: "Member not found" }, { status: 404 })
      }
      // Keyed by the member's auth user id: RLS lets a caller read only their
      // own membership row, so the web app cannot look up someone else's
      // membership id. The backend resolves it within the org.
      const roleChange = await callFastApiAsCaller(
        request,
        `/api/organizations/${encodeURIComponent(orgId)}/members/${encodeURIComponent(String(targetUser.auth_user_id))}`,
        "PATCH",
        { role: requestedRole },
        orgId,
      )
      if (!roleChange.ok) {
        return NextResponse.json(roleChange.payload ?? { error: "Role change failed" }, {
          status: roleChange.status,
        })
      }
    }

    const { data, error } = await supabase
      .from("users")
      .update(updates)
      .eq("org_id", orgId)
      .eq("id", id)
      // No email: signed-in callers can't read that column, and the member list already says who may see it.
      .select("id, org_id, auth_user_id, full_name, avatar_url, job_title, department, role, status, created_at, updated_at")
      .single()

    if (error) {
      return NextResponse.json({ error: error.message }, { status: 500 })
    }

    return NextResponse.json({ member: snakeToCamel<Record<string, unknown>>(data) })
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unknown error" },
      { status: 500 }
    )
  }
}

export async function DELETE(request: NextRequest) {
  try {
    const supabase = createSupabaseRouteClient(request)
    const orgId = await resolveOrgId(supabase, request)
    if (!orgId) {
      return NextResponse.json({ error: "Organization context required" }, { status: 403 })
    }
    await ensureDemoDataForOrg(supabase, orgId)

    const body = await request.json().catch(() => ({}))
    let id = body?.id ? String(body.id) : null
    const email = body?.email ? String(body.email).trim().toLowerCase() : null

    if (!id && !email) {
      return NextResponse.json({ error: "id or email is required" }, { status: 400 })
    }

    // Removing someone is an admin action. Members used to be able to delete
    // any teammate's row here. The membership is removed by the backend
    // (owner/admin check, owner protection, keep-an-owner rule, audit) before
    // the display copy in public.users is touched.
    const { data: authData } = await supabase.auth.getUser()
    const callerId = authData.user?.id
    if (!callerId) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 })
    }
    const { data: callerMembership } = await supabase
      .from("organization_members")
      .select("role")
      .eq("org_id", orgId)
      .eq("user_id", callerId)
      .maybeSingle()
    const callerRole = String(callerMembership?.role ?? "").toLowerCase()
    if (callerRole !== "owner" && callerRole !== "admin") {
      return NextResponse.json({ error: "Only an org admin can remove members" }, { status: 403 })
    }
    if (!id && email) id = await memberIdByEmail(request, orgId, email)
    if (!id) return NextResponse.json({ error: "Member not found" }, { status: 404 })

    const { data: targetUser } = await supabase.from("users").select("auth_user_id").eq("org_id", orgId).eq("id", id).maybeSingle()
    if (!targetUser) {
      return NextResponse.json({ error: "Member not found" }, { status: 404 })
    }
    if (targetUser.auth_user_id) {
      // Keyed by auth user id (the caller cannot read others' membership rows).
      const removal = await callFastApiAsCaller(
        request,
        `/api/organizations/${encodeURIComponent(orgId)}/members/${encodeURIComponent(String(targetUser.auth_user_id))}`,
        "DELETE",
        {},
        orgId,
      )
      // 404: no membership in this org (e.g. an invited user row); the display
      // row can still be removed. Any other refusal stops here.
      if (!removal.ok && removal.status !== 404) {
        return NextResponse.json(removal.payload ?? { error: "Member removal failed" }, {
          status: removal.status,
        })
      }
    }

    const { error } = await supabase.from("users").delete().eq("org_id", orgId).eq("id", id)
    if (error) {
      return NextResponse.json({ error: error.message }, { status: 500 })
    }

    return NextResponse.json({ success: true })
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unknown error" },
      { status: 500 }
    )
  }
}
