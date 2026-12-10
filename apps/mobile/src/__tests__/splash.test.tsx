// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { Splash, SPLASH_MS, SPLASH_REDUCED_MS } from "../ui/Splash"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let host: HTMLDivElement
let root: Root

function setReducedMotion(on: boolean) {
  window.matchMedia = ((query: string) => ({
    matches: on && query.includes("reduce"), media: query, onchange: null,
    addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia
}

beforeEach(() => {
  vi.useFakeTimers()
  setReducedMotion(false)
  host = document.createElement("div")
  document.body.append(host)
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.useRealTimers()
})

describe("launch splash", () => {
  it("announces the start, keeps the art from screen readers, and draws the web CTA orbit, eight connector marks, the hub and the heading", () => {
    act(() => root.render(<Splash />))
    const splash = host.querySelector("[data-testid=splash]")!
    expect(splash.getAttribute("role")).toBe("status")
    expect(splash.textContent).toContain("Gravitre is starting")
    expect(splash.querySelector(".sp-stage")!.getAttribute("aria-hidden")).toBe("true")
    expect(splash.querySelectorAll(".sp-ring")).toHaveLength(3)
    expect(splash.querySelectorAll(".sp-tile svg")).toHaveLength(8)
    expect(splash.querySelectorAll(".sp-hub path")).toHaveLength(2)
    expect(splash.textContent).toContain("Connect your stack.Put Gravitre to work.")
    expect(splash.classList.contains("reduced")).toBe(false)
  })

  it("gets out of the way when the animation ends and says so once", () => {
    const onDone = vi.fn()
    act(() => root.render(<Splash onDone={onDone} />))
    act(() => vi.advanceTimersByTime(SPLASH_MS - 1))
    expect(host.querySelector("[data-testid=splash]")).not.toBeNull()
    expect(onDone).not.toHaveBeenCalled()
    act(() => vi.advanceTimersByTime(1))
    expect(host.querySelector("[data-testid=splash]")).toBeNull()
    expect(onDone).toHaveBeenCalledTimes(1)
  })

  it("a tap skips it, once, and the timer doesn't fire again afterwards", () => {
    const onDone = vi.fn()
    act(() => root.render(<Splash onDone={onDone} />))
    act(() => vi.advanceTimersByTime(400))
    act(() => { host.querySelector("[data-testid=splash]")!.dispatchEvent(new Event("pointerdown", { bubbles: true })) })
    expect(host.querySelector("[data-testid=splash]")).toBeNull()
    act(() => vi.advanceTimersByTime(SPLASH_MS))
    expect(onDone).toHaveBeenCalledTimes(1)
  })

  it("is a short crossfade with Reduce Motion on", () => {
    setReducedMotion(true)
    act(() => root.render(<Splash />))
    expect(host.querySelector(".splash")!.classList.contains("reduced")).toBe(true)
    act(() => vi.advanceTimersByTime(SPLASH_REDUCED_MS))
    expect(host.querySelector("[data-testid=splash]")).toBeNull()
    expect(SPLASH_REDUCED_MS).toBeLessThan(SPLASH_MS)
  })
})
