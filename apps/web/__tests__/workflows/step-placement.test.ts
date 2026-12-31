import { describe, expect, it } from "vitest"
import { nextStepPosition, scrollToShow } from "@/lib/workflows/step-placement"

describe("a new step on the canvas", () => {
  it("never lands on another, however many are added", () => {
    const steps: { x: number; y: number; w: number; h: number }[] = []
    for (let n = 0; n < 12; n += 1) steps.push({ ...nextStepPosition(steps), w: 260, h: 95 })
    steps.forEach((a, i) => steps.slice(i + 1).forEach((b) => expect(b.x >= a.x + a.w || a.x >= b.x + b.w).toBe(true)))
  })
  it("goes beside the furthest step, wherever that was dragged", () => {
    expect(nextStepPosition([{ x: 900, y: 300, w: 200, h: 90 }, { x: 80, y: 120, w: 260, h: 90 }])).toEqual({ x: 1180, y: 300 })
  })
  it("scrolls only as far as needed to show the whole step", () => {
    const view = { left: 0, top: 0, w: 430, h: 700 }
    expect(scrollToShow({ x: 80, y: 120, w: 260, h: 95 }, view)).toEqual({ left: 0, top: 0 })
    expect(scrollToShow({ x: 420, y: 120, w: 260, h: 95 }, view)).toEqual({ left: 290, top: 0 })
    expect(scrollToShow({ x: 80, y: 120, w: 260, h: 95 }, { ...view, left: 600 })).toEqual({ left: 40, top: 0 })
    expect(scrollToShow({ x: 420, y: 120, w: 260, h: 95 }, { ...view, w: 200 })).toEqual({ left: 380, top: 0 })
  })
})
