export const comparisonPolicies = Object.freeze(["baseline", "fixed", "adaptive"])
export const comparisonJitter = Object.freeze(["clean", "uniform", "burst"])
export const comparisonPacing = Object.freeze([1, 2])
export const comparisonSeeds = Object.freeze([1, 2, 3])

export const comparisonFixture = Object.freeze({
  impl: "after", replyS: 6, flushAtS: 3.2, secondReplyDelayS: .4, secondReplyS: 2.5, jitterMaxMs: 300,
})

export const comparisonKey = s => JSON.stringify([s.policy, s.jitterProfile, s.seed, s.ctxRate, s.oddSplit, s.pacing])

export function expectedComparisonKeys(seeds = comparisonSeeds) {
  const keys = new Set()
  for (const policy of comparisonPolicies) for (const jitterProfile of comparisonJitter)
    for (const seed of seeds) for (const ctxRate of [44100, 48000])
      for (const oddSplit of [false, true]) for (const pacing of comparisonPacing)
        keys.add(comparisonKey({ policy, jitterProfile, seed, ctxRate, oddSplit, pacing }))
  return keys
}

export const matchesComparisonFixture = scenario =>
  Object.entries(comparisonFixture).every(([field, expected]) => scenario[field] === expected)
