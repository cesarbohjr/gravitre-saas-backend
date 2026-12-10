import { describe, expect, it, vi } from "vitest"
import { confirmWithLock, lockName, nativeDeviceLock, needsLock, readLockPreference, writeLockPreference, NO_DEVICE_LOCK, type DeviceLock, type LockResult } from "../lib/approval-lock"

const lock = (answer: LockResult, kind: "face" | "passcode" = "face"): DeviceLock & { asked: string[] } => {
  const asked: string[] = []
  return { asked, async status() { return { available: answer !== "unavailable", kind } }, async verify(r) { asked.push(r); return answer } }
}

describe("Face ID / screen lock before approvals", () => {
  it("asks for medium, high and unknown risk, never for low, and never when turned off", () => {
    expect(needsLock(true, "high")).toBe(true)
    expect(needsLock(true, "medium")).toBe(true)
    expect(needsLock(true, null)).toBe(true)
    expect(needsLock(true, "low")).toBe(false)
    expect(needsLock(false, "high")).toBe(false)
  })

  it("lets an approval through only when the phone confirms it's you", async () => {
    const ok = lock("verified")
    expect(await confirmWithLock({ lock: ok, on: true, risk: "high", title: "Send renewal", android: false })).toEqual({ ok: true })
    expect(ok.asked).toEqual(["Approve “Send renewal”"])
    const low = lock("failed")
    expect(await confirmWithLock({ lock: low, on: true, risk: "low", title: "x", android: false })).toEqual({ ok: true })
    expect(low.asked).toEqual([])
  })

  it("says nothing was sent when it's cancelled, fails, or the phone has no lock", async () => {
    const go = (l: DeviceLock, android = false) => confirmWithLock({ lock: l, on: true, risk: "medium", title: "x", android })
    expect(await go(lock("cancelled"))).toEqual({ ok: false, text: "Not approved. Face ID was cancelled, so nothing was sent." })
    expect(await go(lock("failed"), true)).toEqual({ ok: false, text: "Not approved. Screen lock didn't confirm it was you, so nothing was sent." })
    const none = await go(NO_DEVICE_LOCK)
    expect(none.ok).toBe(false)
    expect(!none.ok && none.text).toContain("no Face ID or passcode set up, so nothing was sent")
  })

  it("names the lock as the phone does", () => {
    expect(lockName("face", false)).toBe("Face ID")
    expect(lockName("touch", false)).toBe("Touch ID")
    expect(lockName("passcode", false)).toBe("Passcode")
    expect(lockName("face", true)).toBe("Screen lock")
  })

  it("is on unless this phone turned it off", () => {
    const m = new Map<string, string>()
    const store = { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v) }
    expect(readLockPreference(store)).toBe(true)
    writeLockPreference(false, store)
    expect(readLockPreference(store)).toBe(false)
    writeLockPreference(true, store)
    expect(readLockPreference(store)).toBe(true)
    expect(readLockPreference(null)).toBe(true)
  })
})

describe("the native unlock prompt", () => {
  const plugin = (status: { isAvailable: boolean; biometryType: number; errorCode?: string }, auth: () => Promise<void> = async () => {}) =>
    ({ checkStatus: vi.fn(async () => status), authenticate: vi.fn(auth) })

  it("reads Face ID, Touch ID and a passcode-only phone, and knows when there's no lock at all", async () => {
    expect(await nativeDeviceLock(plugin({ isAvailable: true, biometryType: 2 })).status()).toEqual({ available: true, kind: "face" })
    expect(await nativeDeviceLock(plugin({ isAvailable: true, biometryType: 1 })).status()).toEqual({ available: true, kind: "touch" })
    expect(await nativeDeviceLock(plugin({ isAvailable: false, biometryType: 0, errorCode: "biometryNotEnrolled" })).status()).toEqual({ available: true, kind: "passcode" })
    expect(await nativeDeviceLock(plugin({ isAvailable: false, biometryType: 0, errorCode: "passcodeNotSet" })).status()).toEqual({ available: false, kind: "none" })
  })

  it("asks with the passcode allowed as a fallback, and maps the answers", async () => {
    const p = plugin({ isAvailable: true, biometryType: 2 })
    expect(await nativeDeviceLock(p).verify("Approve x")).toBe("verified")
    expect(p.authenticate).toHaveBeenCalledWith("Approve x", expect.objectContaining({ allowDeviceCredential: true }))
    expect(await nativeDeviceLock(plugin({ isAvailable: true, biometryType: 2 }, async () => { throw "userCancel" })).verify("x")).toBe("cancelled")
    expect(await nativeDeviceLock(plugin({ isAvailable: true, biometryType: 2 }, async () => { throw new Error("authenticationFailed") })).verify("x")).toBe("failed")
    const none = plugin({ isAvailable: false, biometryType: 0, errorCode: "passcodeNotSet" })
    expect(await nativeDeviceLock(none).verify("x")).toBe("unavailable")
    expect(none.authenticate).not.toHaveBeenCalled()
  })
})
