import { readFileSync, writeFileSync } from "node:fs"
import { comparisonJitter, comparisonKey as id, comparisonPacing, comparisonPolicies, expectedComparisonKeys, matchesComparisonFixture } from "./comparison-matrix.mjs"
const [input, output] = process.argv.slice(2)
const x = JSON.parse(readFileSync(input, "utf8"))
const expected = expectedComparisonKeys()
const issues = []
const seen = new Set()
const summaries = {}
const pairedStartupByDelivery = []
const startupPairs = new Map()
const syntheticStartupSupply = {}
const sourceSha = process.env.VOICE_DUPLEX_SOURCE_SHA
if (!/^[a-f0-9]{40}$/.test(sourceSha ?? "") || x.sourceSha !== sourceSha ||
    x.synthetic !== true || x.results.length !== expected.size) issues.push("invalid evidence identity or count")
for (const row of x.results) {
  const key = id(row.scenario)
  if (!expected.has(key) || seen.has(key) || !matchesComparisonFixture(row.scenario)) {
    issues.push("invalid or duplicate scenario " + key)
    continue
  }
  seen.add(key)
  const { policy, jitterProfile, seed, ctxRate, oddSplit, pacing } = row.scenario
  if (policy !== "fixed" && policy !== "adaptive") continue
  const pairKey = JSON.stringify([jitterProfile, seed, ctxRate, oddSplit, pacing])
  const pair = startupPairs.get(pairKey) ?? { pacing, jitterProfile }
  pair[policy] = [row.metrics.firstStartupMs, row.metrics.secondStartupMs]
  startupPairs.set(pairKey, pair)
}
for (const policy of comparisonPolicies) {
  const rows = x.results.filter(r=>r.scenario.policy===policy)
  const starts = []
  let failures = 0, gap = 0, maxResidual = 0
  for (const row of rows) {
    const m = row.metrics
    const values = [m.firstStartupMs,m.secondStartupMs,m.residualMs,m.secondReplySpanMs,m.totals.gapMs,m.totals.jumps,m.totals.hardGapEdges,m.flush.jumps]
    const valid = values.every(v=>Number.isFinite(v)&&v>=0)
    if (!valid) issues.push("invalid measurement "+id(row.scenario))
    const feasibility = m.rateFeasibility
    if (!Array.isArray(row.arrivals) || !row.arrivals.length || !Array.isArray(feasibility) || feasibility.length !== 2 || feasibility.some((f,i)=>f.reply!==i || !Number.isSafeInteger(f.packetCount) || f.packetCount<=0 || !Array.isArray(f.bounds) || f.bounds.length!==4 || f.bounds.some((b,j)=>b.rate!==[1,.99,.97,.95][j] || !Number.isFinite(b.maxSupplyDeficitMs) || b.maxSupplyDeficitMs<0))) issues.push("missing or invalid rate feasibility evidence "+id(row.scenario))
    starts.push(m.firstStartupMs,m.secondStartupMs)
    gap += m.totals.gapMs
    maxResidual = Math.max(maxResidual,m.residualMs)
    if (!valid || row.playerKind!=="worklet" || m.reply1.missing || m.reply2.missing || m.totals.jumps!==0 || m.totals.hardGapEdges!==0 || m.flush.jumps!==0 || m.totals.gapMs>20 || m.residualMs>50 || m.secondReplySpanMs<row.scenario.secondReplyS*1000-50) failures++
  }
  starts.sort((a,b)=>a-b)
  const q = p=>starts[Math.ceil(starts.length*p)-1]
  summaries[policy]={scenarios:rows.length,observations:starts.length,p50:q(.5),p95:q(.95),failures,gap,maxResidual}
  const byJitter = {}
  for (const jitter of comparisonJitter) {
    const replies = rows.filter(row => row.scenario.jitterProfile === jitter)
      .flatMap(row => row.metrics.rateFeasibility ?? [])
    const stats = {}
    for (const field of ["observedStartupMs", "supplyRequiredWaitMs", "startupAboveSupplyBoundMs"]) {
      const values = replies.map(reply => reply[field]).filter(Number.isFinite).sort((a, b) => a - b)
      if (values.length) stats[field] = {
        observations: values.length,
        p50: values[Math.ceil(values.length * .5) - 1],
        p95: values[Math.ceil(values.length * .95) - 1],
      }
    }
    if (Object.keys(stats).length) byJitter[jitter] = stats
  }
  if (Object.keys(byJitter).length) syntheticStartupSupply[policy] = byJitter
}
// Compare like-for-like scenarios without hiding real-time sender regressions
// behind accelerated delivery. These diagnostics do not change thresholds.
const percentile = (values, p) => {
  const sorted = [...values].sort((a, b) => a - b)
  return sorted.length ? sorted[Math.ceil(sorted.length * p) - 1] : null
}
for (const pacing of comparisonPacing) for (const jitterProfile of comparisonJitter) {
  const pairs = [...startupPairs.values()].filter(pair => pair.pacing === pacing && pair.jitterProfile === jitterProfile &&
    pair.fixed?.every(v => Number.isFinite(v) && v >= 0) && pair.adaptive?.every(v => Number.isFinite(v) && v >= 0))
  const fixed = pairs.flatMap(pair => pair.fixed)
  const adaptive = pairs.flatMap(pair => pair.adaptive)
  const deltas = adaptive.map((ms, index) => ms - fixed[index])
  pairedStartupByDelivery.push({
    pacing, jitterProfile, observations: deltas.length,
    fixedP95Ms: percentile(fixed, .95), adaptiveP95Ms: percentile(adaptive, .95),
    pairedDeltaP50Ms: percentile(deltas, .5), pairedDeltaP95Ms: percentile(deltas, .95),
  })
}
const a=summaries.adaptive,f=summaries.fixed
if (!(a.p50<f.p50)) issues.push("adaptive p50 not superior")
if (!(a.p95<f.p95)) issues.push("adaptive p95 not superior")
if (a.failures!==0) issues.push("adaptive acoustic acceptance failures")
if (!(a.gap<=f.gap)) issues.push("adaptive accumulated silence regression")
if (!(a.maxResidual<=50)) issues.push("adaptive interruption residual exceeds bound")
const report={sourceSha:x.sourceSha,syntheticOnly:true,promotionEligible:issues.length===0,issues,summaries,syntheticStartupSupply,pairedStartupByDelivery,liveCertification:"NOT RUN"}
writeFileSync(output,JSON.stringify(report,null,2)+"\n")
console.log(JSON.stringify(report,null,2))
if (!report.promotionEligible) process.exitCode=1
