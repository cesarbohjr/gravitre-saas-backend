/** The time sample data is dated from: the real time, or E2E_SHOT_NOW for pictures that must not change daily. */
export function shotNow(): number {
  const fixed = Date.parse(process.env.E2E_SHOT_NOW ?? "")
  return Number.isNaN(fixed) ? Date.now() : fixed
}
