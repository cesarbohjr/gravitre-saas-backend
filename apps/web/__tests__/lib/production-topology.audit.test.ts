import { afterEach, describe, expect, it, vi } from "vitest"
import {
  PRODUCTION_APP_URL,
  PRODUCTION_BACKEND_URL,
  backendBaseUrl,
  normalizePublicUrl,
  publicAppUrl,
  publicApiUrl,
} from "@/lib/public-urls"
import { voiceFastApiBase } from "@/lib/voice-api-proxy"

afterEach(() => {
  vi.unstubAllEnvs()
})

describe("ECO-008 / DEC-013: production URL and proxy topology contracts", () => {
  it("uses a single canonical Railway backend for API and voice when alias is configured", () => {
    vi.stubEnv("NODE_ENV", "production")
    vi.stubEnv("FASTAPI_BASE_URL", "https://api.gravitre.app/")
    expect(backendBaseUrl()).toBe(PRODUCTION_BACKEND_URL)
    expect(voiceFastApiBase()).toBe(PRODUCTION_BACKEND_URL)
  })

  it("does not route missing production backend configuration to localhost", () => {
    vi.stubEnv("NODE_ENV", "production")
    vi.stubEnv("FASTAPI_BASE_URL", "")
    expect(backendBaseUrl()).toBe(PRODUCTION_BACKEND_URL)
    expect(voiceFastApiBase()).toBe(PRODUCTION_BACKEND_URL)
    expect(voiceFastApiBase()).not.toMatch(/localhost|127\.0\.0\.1/)
  })

  it("retains a configured private upstream without silently routing it elsewhere", () => {
    vi.stubEnv("NODE_ENV", "production")
    vi.stubEnv("FASTAPI_BASE_URL", "https://internal.example.invalid/")
    expect(backendBaseUrl()).toBe("https://internal.example.invalid")
    expect(voiceFastApiBase()).toBe("https://internal.example.invalid")
  })

  it.each(["http://localhost:8000", "http://127.0.0.1:8000", "0.0.0.0:8000", "http://[::1]:8000"])("refuses %s on a hosted site, at run time and while building", async (own) => {
    vi.stubEnv("NODE_ENV", "production")
    vi.stubEnv("FASTAPI_BASE_URL", own)
    const config = (await import("../../next.config.mjs")).default
    expect(backendBaseUrl()).toBe(own) // A production build on a laptop or in CI.
    for (const env of ["production", "preview"]) {
      vi.stubEnv("VERCEL_ENV", env)
      expect(() => backendBaseUrl()).toThrow(/points at this machine/)
      expect(() => voiceFastApiBase()).toThrow(/points at this machine/)
      await expect(config.rewrites()).rejects.toThrow(/points at this machine/)
    }
    vi.stubEnv("FASTAPI_BASE_URL", "https://localhost-tools.example.invalid")
    expect(backendBaseUrl()).toBe("https://localhost-tools.example.invalid")
  })

  it("normalizes platform-host app URLs to the approved public domain", () => {
    vi.stubEnv("NEXT_PUBLIC_APP_URL", "https://preview.vercel.app/")
    expect(publicAppUrl()).toBe(PRODUCTION_APP_URL)
    expect(normalizePublicUrl("https://preview.up.railway.app", PRODUCTION_APP_URL)).toBe(PRODUCTION_APP_URL)
  })

  it("does not advertise the private Railway host as a public API URL", () => {
    vi.stubEnv("NEXT_PUBLIC_APP_URL", "")
    vi.stubEnv("NEXT_PUBLIC_API_URL", "https://internal.up.railway.app")
    expect(publicApiUrl()).toBe("https://gravitre.app/api")
  })
})
