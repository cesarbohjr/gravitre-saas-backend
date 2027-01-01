import { mapAgentStatusToOperator } from "@/lib/agent-display"

type SupabaseClient = {
  from: (table: string) => {
    upsert: (
      payload: Record<string, unknown>,
      options: { onConflict: string },
    ) => PromiseLike<{ error: { message: string } | null }>
  }
}

/** What someone who can't edit an agent may still change about it: how it looks and which voice it has. */
const LOOK = ["icon", "avatar_color", "avatar_url"]
const MEMBER_EDITS = new Set([...LOOK, "personality", "voice_profile", "updated_at"])

/** The database's answer to a change only an owner or admin may make. */
export function agentWriteRefused(error: { code?: string; message: string }) {
  return error.code === "42501"
    ? { body: { error: "Only an owner or admin can change this agent." }, status: 403 }
    : { body: { error: error.message }, status: 500 }
}

/** Copies an edit to the operator row. An edit to looks alone copies only looks, which is all a member may write there. */
export async function syncOperatorEdit(
  supabase: {
    from: (table: string) => ReturnType<SupabaseClient["from"]> & {
      update: (payload: Record<string, unknown>) => {
        eq: (column: string, value: string) => { eq: (column: string, value: string) => PromiseLike<{ error: { message: string } | null }> }
      }
    }
  },
  orgId: string,
  agentRow: Record<string, unknown>,
  edit: Record<string, unknown>,
  userId: string | null,
) {
  if (Object.keys(edit).some((key) => !MEMBER_EDITS.has(key))) return syncOperatorMirror(supabase, orgId, agentRow, userId)
  const looks = LOOK.filter((key) => key in edit)
  if (!looks.length) return
  const payload = Object.fromEntries(looks.map((key) => [key, edit[key]]))
  const { error } = await supabase
    .from("operators")
    .update({ ...payload, updated_at: new Date().toISOString() })
    .eq("org_id", orgId)
    .eq("id", String(agentRow.id))
  if (error) console.warn("[agents] operator look copy failed:", error.message)
}

export async function syncOperatorMirror(
  supabase: SupabaseClient,
  orgId: string,
  agentRow: Record<string, unknown>,
  userId: string | null,
) {
  const agentId = String(agentRow.id ?? "")
  if (!agentId) return

  const operatorPayload: Record<string, unknown> = {
    id: agentId,
    org_id: orgId,
    name: String(agentRow.name ?? "Agent"),
    description:
      (agentRow.description as string | null | undefined) ??
      (agentRow.purpose as string | null | undefined) ??
      null,
    role: (agentRow.role as string | null | undefined) ?? String(agentRow.name ?? "Agent"),
    status: mapAgentStatusToOperator(String(agentRow.status ?? "active")),
    capabilities: Array.isArray(agentRow.capabilities) ? agentRow.capabilities : [],
    config: agentRow.config && typeof agentRow.config === "object" ? agentRow.config : {},
    icon: agentRow.icon ?? null,
    avatar_color: agentRow.avatar_color ?? agentRow.avatarColor ?? null,
    avatar_url: agentRow.avatar_url ?? agentRow.avatarUrl ?? null,
    updated_at: new Date().toISOString(),
  }
  if (userId) {
    operatorPayload.created_by = userId
  }

  const { error } = await supabase.from("operators").upsert(operatorPayload, { onConflict: "id" })
  if (error) {
    console.warn("[agents] operator mirror upsert failed:", error.message)
  }
}
