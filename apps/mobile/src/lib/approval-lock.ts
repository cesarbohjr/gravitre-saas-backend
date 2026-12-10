import type { RiskLevel } from "@web/components/approvals/decision-queue/model"

/*
 * Face ID / screen lock before an approval (founder, 2026-12-10: "Build Face ID / Screen lock
 * before approvals"). The phone asks the person to unlock with Face ID, Touch ID, fingerprint or
 * the phone's passcode before it sends an approve for medium or high risk, or when Gravitre didn't
 * say the risk. It is a check on this phone only: Core is not told, and it does not replace Core's
 * own approval rules. Reject and pause are never locked: saying no is always safe.
 *
 * Fails closed: when the setting is on and the phone can't check, nothing is sent.
 */

/** What the phone can unlock with. "none" means no Face ID, fingerprint or passcode is set up. */
export type LockKind = "face" | "touch" | "fingerprint" | "iris" | "passcode" | "none"

export type LockStatus = { available: boolean; kind: LockKind }

export type LockResult = "verified" | "cancelled" | "failed" | "unavailable"

export type DeviceLock = {
  status(): Promise<LockStatus>
  /** Shows the phone's own unlock prompt. Never throws. */
  verify(reason: string): Promise<LockResult>
}

/** A gate answer for one approval: go ahead, or what to tell the person (nothing was sent). */
export type GateOutcome = { ok: true } | { ok: false; text: string }

/** Asked for before an approve. Callers pass Gravitre's risk, null when it wasn't given. */
export type ConfirmApprove = (risk: RiskLevel | null, title: string) => Promise<GateOutcome>

/** Used where nothing can check the phone's lock (a browser): it can't unlock. */
export const NO_DEVICE_LOCK: DeviceLock = {
  async status() { return { available: false, kind: "none" } },
  async verify() { return "unavailable" },
}

/** Only low risk goes through without the lock. Unknown risk is treated as needing it. */
export function needsLock(on: boolean, risk: RiskLevel | null): boolean {
  return on && risk !== "low"
}

/** The lock as people call it on their phone. */
export function lockName(kind: LockKind, android: boolean): string {
  if (android) return "Screen lock"
  if (kind === "face") return "Face ID"
  if (kind === "touch") return "Touch ID"
  return "Passcode"
}

const PREF = "gravitre.approval-lock"

/** On unless the person turned it off on this phone. */
export function readLockPreference(storage: Pick<Storage, "getItem"> | null = safeStorage()): boolean {
  return storage?.getItem(PREF) !== "off"
}

export function writeLockPreference(on: boolean, storage: Pick<Storage, "setItem"> | null = safeStorage()): void {
  storage?.setItem(PREF, on ? "on" : "off")
}

function safeStorage(): Storage | null {
  try { return typeof localStorage === "undefined" ? null : localStorage } catch { return null }
}

/** The gate itself: checks the lock only when the setting and the risk call for it. */
export async function confirmWithLock(args: { lock: DeviceLock; on: boolean; risk: RiskLevel | null; title: string; android: boolean }): Promise<GateOutcome> {
  if (!needsLock(args.on, args.risk)) return { ok: true }
  const status = await args.lock.status().catch((): LockStatus => ({ available: false, kind: "none" }))
  const name = lockName(status.kind, args.android)
  const result = await args.lock.verify(`Approve “${args.title}”`)
  if (result === "verified") return { ok: true }
  if (result === "cancelled") return { ok: false, text: `Not approved. ${name} was cancelled, so nothing was sent.` }
  if (result === "unavailable") {
    return { ok: false, text: `Not approved. This phone has no ${args.android ? "screen lock" : "Face ID or passcode"} set up, so nothing was sent. Set one up, or turn off ${name} to approve in Settings.` }
  }
  return { ok: false, text: `Not approved. ${name} didn't confirm it was you, so nothing was sent.` }
}

/**
 * The phone's own unlock prompt, through Tauri's biometric plugin. The passcode or screen lock is
 * allowed as a fallback, as iOS and Android do for their own payments and passwords.
 */
export function nativeDeviceLock(plugin: {
  checkStatus: () => Promise<{ isAvailable: boolean; biometryType: number; errorCode?: string }>
  authenticate: (reason: string, options?: { allowDeviceCredential?: boolean; title?: string; cancelTitle?: string; fallbackTitle?: string }) => Promise<void>
}): DeviceLock {
  const kinds: Record<number, LockKind> = { 1: "touch", 2: "face", 3: "iris" }
  return {
    async status() {
      try {
        const s = await plugin.checkStatus()
        if (s.isAvailable) return { available: true, kind: kinds[s.biometryType] ?? "fingerprint" }
        // No Face ID or fingerprint enrolled can still mean a passcode is set; only this says there's none.
        if (s.errorCode === "passcodeNotSet") return { available: false, kind: "none" }
        return { available: true, kind: "passcode" }
      } catch {
        return { available: false, kind: "none" }
      }
    },
    async verify(reason) {
      try {
        const s = await plugin.checkStatus().catch(() => null)
        if (s && !s.isAvailable && s.errorCode === "passcodeNotSet") return "unavailable"
        await plugin.authenticate(reason, { allowDeviceCredential: true, title: "Confirm it's you", cancelTitle: "Cancel", fallbackTitle: "Use passcode" })
        return "verified"
      } catch (err) {
        const text = String(err instanceof Error ? err.message : err)
        if (/userCancel|systemCancel|appCancel|cancel/i.test(text)) return "cancelled"
        if (/passcodeNotSet/i.test(text)) return "unavailable"
        return "failed"
      }
    },
  }
}
