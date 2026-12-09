/**
 * Where the phone keeps its sign-in. Tokens only ever go to the platform's secure storage
 * (iOS Keychain through the native `secret_*` commands); never to localStorage, IndexedDB or a
 * plain file. When secure storage is missing or refuses a write, the session lives in memory for
 * this launch only and the person signs in again next time.
 */
export interface SecureStore {
  readonly kind: "native" | "memory"
  get(name: string): Promise<string | null>
  set(name: string, value: string): Promise<void>
  delete(name: string): Promise<void>
}

export function inTauri(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window
}

export function nativeSecureStore(): SecureStore {
  const call = async <T>(cmd: "secret_get" | "secret_set" | "secret_delete", args: Record<string, unknown>) => {
    const { invoke } = await import("@tauri-apps/api/core")
    return invoke<T>(cmd, args)
  }
  return {
    kind: "native",
    get: (name) => call<string | null>("secret_get", { name }),
    set: (name, value) => call<void>("secret_set", { name, value }),
    delete: (name) => call<void>("secret_delete", { name }),
  }
}

/** Tests and the browser preview. Nothing survives a reload, by design. */
export function memorySecureStore(): SecureStore & { failWrites: boolean } {
  const values = new Map<string, string>()
  return {
    kind: "memory",
    failWrites: false,
    async get(name) {
      return values.get(name) ?? null
    },
    async set(name, value) {
      if (this.failWrites) throw new Error("secure storage unavailable")
      values.set(name, value)
    },
    async delete(name) {
      values.delete(name)
    },
  }
}
