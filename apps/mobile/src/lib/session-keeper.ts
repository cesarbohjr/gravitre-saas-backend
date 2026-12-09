import { belongsTo, isAllowedBase, type DesktopSession } from "@companion/session"
import { PRODUCTION_PROFILE, type PhoneProfile } from "./profile"
import type { SecureStore } from "./secure-store"

export type MobileSession = DesktopSession

/** Whether this sign-in will still be here after the app is closed. */
export type Persistence = "secure" | "this_launch_only"

const NAME = "session"

/**
 * A stored session is used only if it is complete, its tokens go to origins sign-in accepts, and it
 * belongs to this build: a QA build keeps only sessions for its own QA origins (same rule as desktop).
 */
function valid(value: unknown, profile: PhoneProfile): value is MobileSession {
  if (!value || typeof value !== "object") return false
  const s = value as Record<string, unknown>
  return typeof s.accessToken === "string" && s.accessToken.length > 0
    && typeof s.refreshToken === "string"
    && typeof s.orgId === "string" && s.orgId.length > 0
    && typeof s.environment === "string"
    && typeof s.apiBase === "string" && (profile.name === "qa" || isAllowedBase(s.apiBase))
    && typeof s.appBase === "string" && (profile.name === "qa" || isAllowedBase(s.appBase))
    && belongsTo(s as Partial<MobileSession>, profile)
}

/**
 * Keeps the signed-in session. A save counts only when secure storage reads the same value back;
 * otherwise the session is used for this launch and the screen says it won't be remembered.
 * Writes run one at a time in the order they were made, so a slower older write (for example a
 * workspace switch racing a token refresh) can never leave an older refresh token stored last.
 */
export function createSessionKeeper(secure: SecureStore, profile: PhoneProfile = PRODUCTION_PROFILE) {
  let current: MobileSession | null = null
  let persistence: Persistence = "this_launch_only"
  // True when Core ended the session (a refused refresh or a 401), not the person signing out.
  let ended = false
  const listeners = new Set<() => void>()
  const emit = () => listeners.forEach((l) => l())
  let writes: Promise<unknown> = Promise.resolve()
  const queue = <T>(job: () => Promise<T>): Promise<T> => {
    const run = writes.then(job, job)
    writes = run.catch(() => {})
    return run
  }

  return {
    get: () => current,
    persistence: () => persistence,
    ended: () => ended,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },

    async restore(): Promise<MobileSession | null> {
      try {
        const raw = await secure.get(NAME)
        const parsed = raw ? (JSON.parse(raw) as unknown) : null
        current = valid(parsed, profile) ? parsed : null
        persistence = current ? "secure" : "this_launch_only"
        if (raw && !current) await queue(() => secure.delete(NAME)).catch(() => {})
      } catch {
        current = null
      }
      emit()
      return current
    },

    async save(session: MobileSession): Promise<Persistence> {
      current = session
      ended = false
      emit()
      const value = JSON.stringify(session)
      persistence = await queue(async (): Promise<Persistence> => {
        try {
          await secure.set(NAME, value)
          return secure.kind === "native" && (await secure.get(NAME)) === value ? "secure" : "this_launch_only"
        } catch {
          return "this_launch_only"
        }
      })
      emit()
      return persistence
    },

    /** Used by createApi on refresh and on a rejected session (null). */
    set(session: MobileSession | null) {
      if (session) {
        void this.save(session)
        return
      }
      current = null
      ended = true
      void queue(() => secure.delete(NAME)).catch(() => {})
      emit()
    },

    async clear() {
      current = null
      ended = false
      persistence = "this_launch_only"
      emit()
      await queue(() => secure.delete(NAME)).catch(() => {})
    },
  }
}

export type SessionKeeper = ReturnType<typeof createSessionKeeper>

export const NOT_REMEMBERED = "You're signed in for now. This phone couldn't save your sign-in securely, so you'll sign in again next time you open Gravitre."
export const SESSION_ENDED = "Your session ended, so this phone signed out. Sign in again to keep going."
