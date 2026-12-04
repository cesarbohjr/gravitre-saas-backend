// Mirrors the earlier Voice comparison's synthetic clean/uniform/burst bands.
export function jitterDelay(profile, elapsedMs, draw, maximumMs) {
  if (profile === "clean") return 0
  if (profile === "uniform") return draw * maximumMs
  if (profile === "burst") {
    return (Math.floor(elapsedMs / 400) % 3 === 1 ? .75 + .25 * draw : .1 * draw) * maximumMs
  }
  throw new Error("Unknown synthetic jitter profile")
}

export function pairedMatrixOptions(args, { quick, enforce }) {
  const read = (flag, fallback) => {
    const indexes = args.flatMap((value, i) => value === flag ? [i] : [])
    if (!indexes.length) return fallback
    if (indexes.length !== 1 || !args[indexes[0] + 1] || args[indexes[0] + 1].startsWith("--")) {
      throw new Error(`Missing or repeated ${flag}`)
    }
    if (!quick || !enforce) throw new Error("Explicit profiles or seeds require the complete quick standing gate")
    return args[indexes[0] + 1]
  }
  const jitterProfile = read("--jitter-profile", "uniform")
  const seed = read("--seed", "1")
  if (!["clean", "uniform", "burst"].includes(jitterProfile)) throw new Error("Unknown synthetic jitter profile")
  if (!["1", "2", "3"].includes(seed)) throw new Error("Expected seed 1, 2, or 3")
  return { jitterProfile, seeds: quick ? [Number(seed)] : [1, 2, 3] }
}
