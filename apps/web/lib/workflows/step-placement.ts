/** Where a new step goes on the canvas, and how far to scroll so it can be seen. */

type Box = { x: number; y: number; w: number; h: number }

const GAP = 80

/** To the right of the furthest step and level with it, so steps never land on one another. */
export function nextStepPosition(steps: Box[]): { x: number; y: number } {
  if (steps.length === 0) return { x: 80, y: 120 }
  const last = steps.reduce((far, step) => (step.x + step.w > far.x + far.w ? step : far))
  return { x: last.x + last.w + GAP, y: last.y }
}

/** The smallest scroll that shows the whole step; its start wins when the view is narrower than the step. */
export function scrollToShow(step: Box, view: { left: number; top: number; w: number; h: number }, pad = 40) {
  const along = (from: number, size: number, start: number, room: number) =>
    from - pad < start ? Math.max(0, from - pad) : from + size + pad > start + room ? Math.max(0, Math.min(from - pad, from + size + pad - room)) : start
  return { left: along(step.x, step.w, view.left, view.w), top: along(step.y, step.h, view.top, view.h) }
}
