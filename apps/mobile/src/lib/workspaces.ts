import type { Me } from "@companion/api"
import type { MobileSession, Persistence } from "./session-keeper"

export type Workspace = Me["organizations"][number]

export const WORKSPACE_NOT_YOURS = "Gravitre doesn't list that workspace for your account. Nothing changed."

/**
 * The workspaces this phone may switch to: exactly the ones Core lists for the signed-in person,
 * in Core's order. Nothing is offered from memory, a link or an earlier account.
 */
export function workspaceChoices(me: Pick<Me, "organizations"> | null): Workspace[] {
  if (!me) return []
  const seen = new Set<string>()
  return me.organizations.filter((o) => o.id && !seen.has(o.id) && seen.add(o.id))
}

export type SwitchResult =
  | { kind: "unchanged" }
  | { kind: "refused"; message: string }
  | { kind: "switched"; name: string; persistence: Persistence }

/**
 * Moves the session to another workspace the person belongs to. The environment stays as it was.
 * The screens are keyed by workspace, so everything shown for the old one is dropped, and every
 * read or write that started before the switch is ignored or refused by its workspace check.
 * Held decisions stay with the workspace they were made in.
 */
export async function switchWorkspace(
  keeper: { get: () => MobileSession | null; save: (s: MobileSession) => Promise<Persistence> },
  me: Pick<Me, "organizations"> | null,
  orgId: string,
): Promise<SwitchResult> {
  const session = keeper.get()
  if (!session) return { kind: "refused", message: "You're signed out. Nothing changed." }
  if (session.orgId === orgId) return { kind: "unchanged" }
  const target = workspaceChoices(me).find((o) => o.id === orgId)
  if (!target) return { kind: "refused", message: WORKSPACE_NOT_YOURS }
  const persistence = await keeper.save({ ...session, orgId })
  return { kind: "switched", name: target.name, persistence }
}
