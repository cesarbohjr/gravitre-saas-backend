/*
 * Driving mode: what the driver is told and agrees to before the first drive (FRONT-007, "Disclose
 * auto-saving, consent, retention/deletion/export"). Behind the gate, like the rest of Driving: nothing
 * in the app opens it yet.
 *
 * Front states only what the phone itself does. Everything about what Gravitre keeps — whether
 * spoken turns are saved, how long, and how to delete or export them — comes from Core's answer
 * (`DrivingPolicy`). Until Core has answered, the screen says so and offers no way to turn Driving
 * mode on. The field names below are Front's proposal for Core to confirm or replace; no wording here
 * invents a retention period or a deletion path.
 *
 * Consent is recorded on this phone, per account, workspace and environment, and for the exact
 * disclosure: if the wording or Core's answer changes, the driver is asked again. It is not a Core
 * record of consent; Core has published no such field.
 */

/** Core's answer about driving conversations. Every field is required; anything else is "no answer". */
export type DrivingPolicy = {
  /** Spoken turns and answers are saved to the workspace's Ask history. */
  savesConversations: boolean
  /** Days a saved driving conversation is kept; null means until someone deletes it. */
  keptForDays: number | null
  /** Where a saved conversation can be deleted. */
  deletion: "in_app" | "admin" | "unavailable"
  /** Where a saved conversation can be exported. */
  export: "in_app" | "admin" | "unavailable"
}

/** Bumped whenever the fixed wording below changes, so earlier consent no longer counts. */
export const DISCLOSURE_VERSION = 1

/** The only policy accepted: exactly the published fields with valid values. */
export function readDrivingPolicy(value: unknown): DrivingPolicy | null {
  if (!value || typeof value !== "object") return null
  const v = value as Record<string, unknown>
  const where = (x: unknown): x is DrivingPolicy["deletion"] => x === "in_app" || x === "admin" || x === "unavailable"
  if (typeof v.savesConversations !== "boolean") return null
  if (!(v.keptForDays === null || (typeof v.keptForDays === "number" && Number.isInteger(v.keptForDays) && v.keptForDays > 0))) return null
  if (!where(v.deletion) || !where(v.export)) return null
  return { savesConversations: v.savesConversations, keptForDays: v.keptForDays, deletion: v.deletion, export: v.export }
}

export const DRIVING_POLICY_MISSING =
  "Gravitre hasn't confirmed yet what is saved from a drive, how long it's kept, or how to delete or export it. Driving mode stays off until it has."

/** The fixed lines: what Driving mode does on this phone. Each is backed by the phone's own code. */
export function phoneLines(): string[] {
  return [
    "You talk and Gravitre answers out loud. While you drive, the screen shows only whether it's listening or answering.",
    "Approvals aren't decided in Driving mode. They wait until you're parked.",
    "This phone doesn't save recordings of your voice.",
  ]
}

/** The lines from Core's answer, in plain words; empty when there is no answer. */
export function policyLines(policy: DrivingPolicy | null, workspace: string): string[] {
  if (!policy) return []
  if (!policy.savesConversations) return [`Drives aren't saved to ${workspace}'s history.`]
  const kept = policy.keptForDays === null
    ? "They're kept until they're deleted."
    : `They're kept for ${policy.keptForDays === 1 ? "1 day" : `${policy.keptForDays} days`}.`
  const where = (w: DrivingPolicy["deletion"], verb: string) =>
    w === "in_app" ? `You can ${verb} a conversation from Ask.` : w === "admin" ? `A workspace admin can ${verb} them.` : `They can't be ${verb === "delete" ? "deleted" : "exported"} yet.`
  return [
    `What you say and Gravitre's answers are saved in Ask in ${workspace}, with the date, time and a title.`,
    kept,
    where(policy.deletion, "delete"),
    where(policy.export, "export"),
  ]
}

export type ConsentScope = { userId: string; apiBase: string; orgId: string; environment: string }

const KEY = "gravitre.driving.consent"

function scopeId(s: ConsentScope): string {
  return [s.userId, s.apiBase, s.orgId, s.environment].join("|")
}

/** What exactly was agreed to: the wording version and Core's answer at the time. */
export function consentFingerprint(policy: DrivingPolicy): string {
  return JSON.stringify([DISCLOSURE_VERSION, policy.savesConversations, policy.keptForDays, policy.deletion, policy.export])
}

function read(storage: Pick<Storage, "getItem"> | null): Record<string, string> {
  try {
    const parsed = JSON.parse(storage?.getItem(KEY) ?? "{}") as unknown
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? (parsed as Record<string, string>) : {}
  } catch {
    return {}
  }
}

/** True only for consent to this exact disclosure and policy, by this account in this workspace. */
export function hasDrivingConsent(scope: ConsentScope | null, policy: DrivingPolicy | null, storage: Pick<Storage, "getItem"> | null = safeStorage()): boolean {
  if (!scope || !scope.userId || !policy) return false
  return read(storage)[scopeId(scope)] === consentFingerprint(policy)
}

/** Records consent. Refused without Core's answer or a known account: there is nothing to agree to. */
export function recordDrivingConsent(scope: ConsentScope | null, policy: DrivingPolicy | null, storage: Pick<Storage, "getItem" | "setItem"> | null = safeStorage()): boolean {
  if (!scope || !scope.userId || !policy || !storage) return false
  const all = read(storage)
  all[scopeId(scope)] = consentFingerprint(policy)
  try {
    storage.setItem(KEY, JSON.stringify(all))
  } catch {
    return false
  }
  return hasDrivingConsent(scope, policy, storage)
}

export function withdrawDrivingConsent(scope: ConsentScope, storage: Pick<Storage, "getItem" | "setItem"> | null = safeStorage()): void {
  if (!storage) return
  const all = read(storage)
  delete all[scopeId(scope)]
  try { storage.setItem(KEY, JSON.stringify(all)) } catch { /* nothing stored, nothing to withdraw */ }
}

function safeStorage(): Storage | null {
  try { return typeof localStorage === "undefined" ? null : localStorage } catch { return null }
}
