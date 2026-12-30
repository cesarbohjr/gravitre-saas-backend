// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { AuthRetryableFetchError } from "@supabase/supabase-js"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const auth = vi.hoisted(() => ({ getUser: vi.fn(), getSession: vi.fn(), changed: null as null | ((event: string, session: unknown) => void) }))
vi.mock("@/lib/supabaseClient", () => ({
  hasSupabasePublicEnv: true,
  supabaseClient: {
    auth: {
      getUser: auth.getUser,
      getSession: auth.getSession,
      onAuthStateChange: (heard: typeof auth.changed) => {
        auth.changed = heard
        return { data: { subscription: { unsubscribe: vi.fn() } } }
      },
    },
  },
}))

import { AuthProvider, useAuth } from "@/lib/auth-context"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const person = { id: "p1" }
const stored = { data: { session: { user: person, access_token: "t" } }, error: null }
let root: Root
let page: HTMLDivElement
const Who = () => {
  const { user, loading } = useAuth()
  return <p>{loading ? "checking" : user ? "signed in" : "signed out"}</p>
}
const open = () => act(async () => root.render(<AuthProvider><Who /></AuthProvider>))
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

beforeEach(() => {
  vi.useFakeTimers()
  vi.spyOn(console, "warn").mockImplementation(() => undefined)
  page = document.createElement("div")
  root = createRoot(page)
  auth.getSession.mockResolvedValue(stored)
})
afterEach(async () => {
  await act(async () => root.unmount())
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe("a sign-in check that is slow or lost", () => {
  it("keeps a signed-in person signed in while the answer is late", async () => {
    auth.getUser.mockReturnValue(new Promise(() => undefined))
    await open()
    expect(page.textContent).toBe("checking")
    await wait(5_000)
    expect(page.textContent).toBe("signed in")
  })

  it("keeps the session it was already told about when reading it back is slow too", async () => {
    auth.getUser.mockReturnValue(new Promise(() => undefined))
    auth.getSession.mockReturnValue(new Promise(() => undefined))
    await open()
    await act(async () => auth.changed!("INITIAL_SESSION", stored.data.session))
    await wait(10_000)
    expect(page.textContent).toBe("signed in")
  })

  it("keeps them signed in when the answer couldn't be fetched", async () => {
    auth.getUser.mockResolvedValue({ data: { user: null }, error: new AuthRetryableFetchError("offline", 0) })
    await open()
    expect(page.textContent).toBe("signed in")
  })

  it("signs them out when the late answer says the session isn't valid", async () => {
    let answer!: (value: unknown) => void
    auth.getUser.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    await open()
    await wait(5_000)
    await act(async () => answer({ data: { user: null }, error: new Error("invalid") }))
    expect(page.textContent).toBe("signed out")
  })

  it("signs them out at once when the session is refused", async () => {
    auth.getUser.mockResolvedValue({ data: { user: null }, error: new Error("invalid") })
    await open()
    expect(page.textContent).toBe("signed out")
  })

  it("is signed out when no session is stored", async () => {
    auth.getUser.mockReturnValue(new Promise(() => undefined))
    auth.getSession.mockResolvedValue({ data: { session: null }, error: null })
    await open()
    await wait(5_000)
    expect(page.textContent).toBe("signed out")
  })
})
