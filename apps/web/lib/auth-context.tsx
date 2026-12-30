"use client"

import { createContext, useContext, useEffect, useState, useCallback, useRef, type ReactNode } from "react"
import { hasSupabasePublicEnv, supabaseClient } from "@/lib/supabaseClient"
import { isAuthRetryableFetchError, type User, type Session } from "@supabase/supabase-js"

export interface AuthContextType {
  user: User | null
  session: Session | null
  loading: boolean
  signOut: () => Promise<void>
  refreshSession: () => Promise<void>
}

/**
 * Exported so the screenshot harness (app/e2e/shots) can supply a fixed signed-in
 * user without a live Supabase session. Application code should use `useAuth`;
 * nothing outside the harness should provide this context directly.
 */
export const AuthContext = createContext<AuthContextType | undefined>(undefined)
const AUTH_INIT_TIMEOUT_MS = 5000
// supabase-js getUser()/getSession() can hang indefinitely during a concurrent
// token refresh or a network stall. Since every apiFetch awaits getAccessToken
// before sending, an unbounded hang leaves SWR stuck in isLoading forever
// (perpetual skeletons). Bound each auth call so it degrades to null instead.
const ACCESS_TOKEN_TIMEOUT_MS = 8000

function withTimeout<T>(promise: Promise<T>, timeoutMs: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("Auth initialization timed out")), timeoutMs)
    promise
      .then((value) => {
        clearTimeout(timer)
        resolve(value)
      })
      .catch((error) => {
        clearTimeout(timer)
        reject(error)
      })
  })
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [session, setSession] = useState<Session | null>(null)
  const [loading, setLoading] = useState(hasSupabasePublicEnv)
  const e2eSignedOutRef = useRef(false)

  useEffect(() => {
    if (!hasSupabasePublicEnv) {
      return
    }

    let mounted = true

    // Validate with Supabase before trusting local session storage.
    const check = supabaseClient.auth.getUser()
    const signedOut = () => {
      setSession(null)
      setUser(null)
    }
    // A slow or lost answer isn't "signed out": sending a signed-in person to the sign-in page would lose what they were doing.
    // Go by the stored session until the answer comes. It opens nothing by itself, because the API verifies it on every request.
    const goByStoredSession = async () => {
      const stored = await withTimeout(supabaseClient.auth.getSession(), AUTH_INIT_TIMEOUT_MS).catch(() => null)
      const session = stored?.data.session
      if (!mounted || e2eSignedOutRef.current || !session) return
      setSession(session)
      setUser(session.user)
    }
    withTimeout(check, AUTH_INIT_TIMEOUT_MS)
      .then(({ data: { user }, error }) => {
        if (!mounted || e2eSignedOutRef.current) return
        if (!user && isAuthRetryableFetchError(error)) return goByStoredSession()
        setUser(user ?? null)
        if (user) {
          void supabaseClient.auth.getSession().then(({ data: { session } }) => {
            if (!mounted) return
            setSession(session)
          })
        } else {
          setSession(null)
        }
      })
      .catch((err) => {
        console.warn("[v0] Auth session check failed:", err)
        void check.then(({ data: { user }, error }) => {
          if (mounted && !user && !isAuthRetryableFetchError(error)) signedOut()
        }, () => undefined)
        return goByStoredSession()
      })
      .finally(() => {
        if (!mounted) return
        setLoading(false)
      })

    // Subscribe to auth changes
    const {
      data: { subscription },
    } = supabaseClient.auth.onAuthStateChange((event, session) => {
      if (!mounted || e2eSignedOutRef.current) return
      if (event === "SIGNED_OUT") {
        setSession(null)
        setUser(null)
        setLoading(false)
        return
      }
      if (session) {
        setSession(session)
        setUser(session.user ?? null)
        setLoading(false)
      }
    })

    return () => {
      mounted = false
      subscription.unsubscribe()
    }
  }, [])

  const signOut = useCallback(async () => {
    await supabaseClient.auth.signOut()
    setUser(null)
    setSession(null)
    window.location.assign("/login")
  }, [])

  const refreshSession = useCallback(async () => {
    const { data: { session } } = await supabaseClient.auth.refreshSession()
    setSession(session)
    setUser(session?.user ?? null)
  }, [])

  useEffect(() => {
    if (process.env.NEXT_PUBLIC_PLAYWRIGHT_E2E !== "1") return
    const w = window as Window & {
      __GRAVITRE_AUTH_TEST?: { clearSession: () => void }
    }
    w.__GRAVITRE_AUTH_TEST = {
      clearSession: () => {
        e2eSignedOutRef.current = true
        setUser(null)
        setSession(null)
        setLoading(false)
      },
    }
    return () => {
      delete w.__GRAVITRE_AUTH_TEST
    }
  }, [])

  return (
    <AuthContext.Provider value={{ user, session, loading, signOut, refreshSession }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (context === undefined) {
    throw new Error("useAuth must be used within an AuthProvider")
  }
  return context
}

// Helper to get access token for API requests
export async function getAccessToken(): Promise<string | null> {
  if (
    (process.env.NODE_ENV !== "production" || process.env.NEXT_PUBLIC_PLAYWRIGHT_E2E === "1") &&
    typeof window !== "undefined"
  ) {
    const e2eWindow = window as Window & {
      __GRAVITRE_AI_INSTRUMENT?: boolean
      __GRAVITRE_VOICE_DUPLEX_HARNESS?: boolean
    }
    const path = window.location.pathname
    if (/^\/e2e\/shots(?:\/|$)/.test(path) && e2eWindow.__GRAVITRE_AI_INSTRUMENT) {
      return "shot-access-token"
    }
    // The voice duplex guard drives the real Pipecat client against a local
    // harness server that does not check auth; it only needs a token to exist.
    if (/^\/e2e\/voice-duplex(?:\/|$)/.test(path) && e2eWindow.__GRAVITRE_VOICE_DUPLEX_HARNESS) {
      return "voice-duplex-harness-token"
    }
  }
  if (!hasSupabasePublicEnv) return null
  
  try {
    // getSession() reads the stored session and refreshes it when it is close
    // to expiry; it does not call the network otherwise. This used to call
    // getUser() first, which is a round trip to /auth/v1/user on EVERY API
    // request (~20 per page load, each through the same-origin auth proxy and
    // middleware). The backend verifies the JWT on every call, and
    // AuthProvider still validates the user once at startup.
    const {
      data: { session },
      error,
    } = await withTimeout(supabaseClient.auth.getSession(), ACCESS_TOKEN_TIMEOUT_MS)

    if (error) {
      console.warn("[v0] getAccessToken error:", error.message)
      return null
    }

    if (!session) {
      const {
        data: { session: refreshedSession },
        error: refreshError,
      } = await withTimeout(supabaseClient.auth.refreshSession(), ACCESS_TOKEN_TIMEOUT_MS)

      if (refreshError) {
        console.warn("[v0] Session refresh failed:", refreshError.message)
        return null
      }

      return refreshedSession?.access_token ?? null
    }

    return session.access_token
  } catch (err) {
    console.warn("[v0] getAccessToken exception:", err)
    return null
  }
}
