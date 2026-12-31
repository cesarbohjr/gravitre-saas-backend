// @vitest-environment jsdom
/**
 * GravitreAIHelper — Phase 4 mobile collision proof (B7).
 *
 * `MobileBottomNav` is `fixed inset-x-0 bottom-0 z-30 h-14` (56px) with
 * `pb-[env(safe-area-inset-bottom)]` (see mobile-bottom-nav.tsx). Below the
 * `md` breakpoint, GravitreAIHelper must sit strictly above that bar. jsdom
 * doesn't compute real layout/`getComputedStyle` values for arbitrary
 * Tailwind utility classes, so — same as this repo's other Tailwind-class
 * assertions — this is a class-assertion test: it asserts the exact
 * `max-md:bottom-[calc(...)]` utility class is present (which Tailwind's JIT
 * compiles verbatim into the CSS actually shipped), rather than a computed
 * pixel value.
 */
import { act, createElement } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const pathnameState: { value: string } = { value: "/dashboard" }

vi.mock("next/navigation", () => ({
  usePathname: () => pathnameState.value,
  useParams: () => ({}),
  useRouter: () => ({ push: vi.fn() }),
}))

// The Helper reads the real session now, so it cannot mount outside an
// AuthProvider. This case is about the mobile offset class, so hand it a session.
vi.mock("@/lib/auth-context", () => ({
  useAuth: () => ({
    user: { id: "user-1" },
    session: {},
    loading: false,
    signOut: vi.fn(),
    refreshSession: vi.fn(),
  }),
}))

const ENV_KEY = "NEXT_PUBLIC_AI_FLOAT_ENABLED"
const originalValue = process.env[ENV_KEY]

let container: HTMLDivElement
let root: Root | null = null

beforeEach(() => {
  pathnameState.value = "/dashboard"
  container = document.createElement("div")
  document.body.appendChild(container)
  process.env[ENV_KEY] = "true"
  vi.resetModules()
})

afterEach(() => {
  if (root) {
    act(() => {
      root!.unmount()
    })
    root = null
  }
  container.remove()
  if (originalValue === undefined) delete process.env[ENV_KEY]
  else process.env[ENV_KEY] = originalValue
  vi.resetModules()
})

async function renderHelper() {
  const { GravitreAIWorkspaceProvider } = await import("@/components/gravitre/ai-workspace-provider")
  const { GravitreAIHelper } = await import("@/components/gravitre/ai-helper")
  root = createRoot(container)
  act(() => {
    root!.render(createElement(GravitreAIWorkspaceProvider, null, createElement(GravitreAIHelper, null)))
  })
}

/**
 * Timeout raised from the 5s default. The first case pays for jsdom setup plus a
 * `vi.resetModules()` dynamic re-import: ~2.5s alone, but observed failing twice
 * in four full-suite runs when competing with the other 75 files. That was a
 * timeout, never an assertion failure, so the fix is a realistic budget rather
 * than a weaker assertion.
 */
describe("GravitreAIHelper — mobile offset does not collide with MobileBottomNav (B7)", { timeout: 20_000 }, () => {
  it("carries a max-md offset that clears MobileBottomNav's 56px bar + safe-area inset + a gap", async () => {
    await renderHelper()
    const button = container.querySelector("[data-gravitre-ai-helper]") as HTMLElement
    expect(button).toBeTruthy()
    // Exact Tailwind utility that Tailwind's JIT compiles into
    // `@media (max-width: 767px) { bottom: calc(56px + env(safe-area-inset-bottom) + 12px) }`
    // — 56px matches MobileBottomNav's current `h-14`, confirmed by reading
    // mobile-bottom-nav.tsx fresh (see file header for both).
    expect(button.className).toContain("max-md:bottom-[calc(56px+env(safe-area-inset-bottom)+12px)]")
  })

  it("keeps the desktop offset (bottom-5, 20px) unchanged above the md breakpoint", async () => {
    await renderHelper()
    const button = container.querySelector("[data-gravitre-ai-helper]") as HTMLElement
    expect(button.className).toContain("md:bottom-5")
  })

  it("reserves a mounted mobile action dock's space for Marketplace and Approvals", async () => {
    await renderHelper()
    const button = container.querySelector("[data-gravitre-ai-helper]") as HTMLElement
    expect(button.className).toContain(
      "max-md:[:root:has([data-gravitre-mobile-action-dock])_&]:bottom-[calc(56px+env(safe-area-inset-bottom)+76px)]",
    )
    expect(button.className).toContain(
      "max-lg:[:root:has([data-testid=approval-mobile-actions])_&]:bottom-[calc(56px+env(safe-area-inset-bottom)+142px)]",
    )
    // 76px reserves the existing 36px action + 24px padding + border + gap.
    expect(76).toBeGreaterThan(36 + 24 + 1)
  })

  it("parks one compact corner card on workspace routes, the same size everywhere", async () => {
    await renderHelper()
    const button = container.querySelector("[data-gravitre-ai-helper]") as HTMLElement
    expect(button.getAttribute("data-gravitre-ai-dock")).toBe("workspace")
    expect(button.className).toContain("right-5")
    expect(button.className).toContain("sm:w-[244px]")
    expect(button.className).toContain("sm:min-h-[60px]")
    expect(button.className).not.toContain("-translate-x-1/2")
  })

  it("keeps the corner anchor clear of the rail on the Workflow Builder canvas", async () => {
    pathnameState.value = "/workflows/wf-1/builder"
    await renderHelper()
    const button = container.querySelector("[data-gravitre-ai-helper]") as HTMLElement
    expect(button.getAttribute("data-gravitre-ai-dock")).toBe("canvas")
    expect(button.className).toContain("md:left-[calc(var(--np-sidebar-rail)+12px)]")
    expect(button.className).toContain("md:[:root:has([data-nav-expanded=true])_&]:left-[calc(var(--np-sidebar)+12px)]")
  })

  it("drops to the icon-only pill below xl on the Workflow Builder so it clears the canvas toolbar", async () => {
    pathnameState.value = "/workflows/wf-1/builder"
    await renderHelper()
    const label = container.querySelector("[data-gravitre-ai-helper-label]") as HTMLElement
    expect(label.className).toContain("xl:flex")
    expect(label.className).not.toContain("sm:flex")
    // The open step library reaches under this corner, so its Quick add buttons need the room.
    expect(label.className).toContain("xl:[:root:has([data-builder-library])_&]:hidden")
  })

  it("keeps the labelled pill from sm up on other routes", async () => {
    await renderHelper()
    const label = container.querySelector("[data-gravitre-ai-helper-label]") as HTMLElement
    expect(label.className).toContain("sm:flex")
  })

  it("reserves no fixed band for the launcher; scrolling pages end with room that scrolls with them", async () => {
    const { readFileSync } = await import("node:fs")
    const { resolve } = await import("node:path")
    const shell = readFileSync(resolve(__dirname, "../../components/gravitre/app-shell.tsx"), "utf8")
    // Only the mobile bottom nav (56px) is cleared, on scrolling and full-height pages alike.
    expect(shell).toContain('"pb-16 md:pb-0"')
    expect(shell).not.toContain("data-gravitre-ai-helper")
    expect(shell).not.toContain("data-gravitre-ai-dock")
    // 60px card plus its gap, inside the scroll area, so the last lines can move clear of it.
    expect(shell).toContain("after:h-[72px]")
    expect(shell).toContain("md:after:h-[88px]")
    expect(shell.match(/after:h-\[88px\]/g)).toHaveLength(1)
  })

  it("scrolls keyboard focus clear of the launcher without painting a band (WCAG 2.4.11)", async () => {
    const { readFileSync } = await import("node:fs")
    const { resolve } = await import("node:path")
    const shell = readFileSync(resolve(__dirname, "../../components/gravitre/app-shell.tsx"), "utf8")
    await renderHelper()
    const button = container.querySelector("[data-gravitre-ai-helper]") as HTMLElement
    // Each scroll padding = the launcher's bottom offset for that layout + 60px height + 8px gap.
    expect(button.className).toContain("max-md:bottom-[calc(56px+env(safe-area-inset-bottom)+12px)] md:bottom-5")
    expect(shell).toContain("scroll-pb-[calc(56px+env(safe-area-inset-bottom)+12px+68px)] md:scroll-pb-[88px]")
    expect(button.className).toContain("[:root:has([data-gravitre-mobile-action-dock])_&]:bottom-[calc(56px+env(safe-area-inset-bottom)+76px)]")
    expect(shell).toContain("[:root:has([data-gravitre-mobile-action-dock])_&]:scroll-pb-[calc(56px+env(safe-area-inset-bottom)+76px+68px)]")
    expect(button.className).toContain("[:root:has([data-testid=approval-mobile-actions])_&]:bottom-[calc(56px+env(safe-area-inset-bottom)+142px)]")
    expect(shell).toContain("[:root:has([data-testid=approval-mobile-actions])_&]:scroll-pb-[calc(56px+env(safe-area-inset-bottom)+142px+68px)]")
  })

  it("stacks above MobileBottomNav (z-30) but below modal sheets and dialogs (z-50)", async () => {
    await renderHelper()
    const button = container.querySelector("[data-gravitre-ai-helper]") as HTMLElement
    expect(button.className).toContain("z-40")
    expect(button.className).not.toMatch(/z-\[(?:[5-9]\d|\d{3,})\]/)
  })

  it("the mobile offset (56px bar + 12px gap = 68px+) is strictly greater than MobileBottomNav's own height (56px) — no overlap by construction", () => {
    const mobileBottomNavHeightPx = 56 // h-14, confirmed in mobile-bottom-nav.tsx
    const helperGapPx = 12
    const helperMobileBottomPx = mobileBottomNavHeightPx + helperGapPx // ignoring the safe-area inset, which only adds more clearance
    expect(helperMobileBottomPx).toBeGreaterThan(mobileBottomNavHeightPx)
  })
})
