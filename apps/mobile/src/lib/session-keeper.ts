import type { DesktopSession } from "@companion/session"
import type { SecureStore } from "./secure-store"

export type MobileSession = DesktopSession

/** Whether this sign-in will still be here after the app is closed. */
export type Persistence = "secure" | "this_launch_only"

const NAME = "session"

function valid(value: unknown): value is MobileSession {
  if (!value || typeof value !== "object") return false
  const s = value as Record<string, unknown>
  return typeof s.accessToken === "string" && s.accessToken.length > 0
    && typeof s.refreshToken === "string"
    && typeof s.orgId === "string" && s.orgId.length > 0
    && typeof s.environment === "string"
    && typeof s.apiBase === "string" && typeof s.appBase === "string"
}

/**
 * Keeps the signed-in session. A save counts only when secure storage reads the same value back;
 * otherwise the session is used for this launch and the screen says it won't be remembered.
 */
export function createSessionKeeper(secure: SecureStore) {
  let current: MobileSession | null = null
  let persistence: Persistence = "this_launch_only"
  const listeners = new Set<() => void>()
  const emit = () => listeners.forEach((l) => l())

  return {
    get: () => current,
    persistence: () => persistence,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },

    async restore(): Promise<MobileSession | null> {
      try {
        const raw = await secure.get(NAME)
        const parsed = raw ? (JSON.parse(raw) as unknown) : null
        current = valid(parsed) ? parsed : null
        persistence = current ? "secure" : "this_launch_only"
        if (raw && !current) await secure.delete(NAME).catch(() => {})
      } catch {
        current = null
      }
      emit()
      return current
    },

    async save(session: MobileSession): Promise<Persistence> {
      current = session
      const value = JSON.stringify(session)
      try {
        await secure.set(NAME, value)
        persistence = secure.kind === "native" && (await secure.get(NAME)) === value ? "secure" : "this_launch_only"
      } catch {
        persistence = "this_launch_only"
      }
      emit()
      return persistence
    },

    /** Used by createApi on refresh and on a rejected session (null). */
    set(session: MobileSession | null) {
      current = session
      if (session) void this.save(session)
      else void secure.delete(NAME).catch(() => {})
      emit()
    },

    async clear() {
      current = null
      persistence = "this_launch_only"
      await secure.delete(NAME).catch(() => {})
      emit()
    },
  }
}

export type SessionKeeper = ReturnType<typeof createSessionKeeper>

export const NOT_REMEMBERED = "You're signed in for now. This phone couldn't save your sign-in securely, so you'll sign in again next time you open Gravitre."
