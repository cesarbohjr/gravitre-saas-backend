// The Voice #610 standing gate. This is synthetic PCM continuity, not the
// user-onset-to-audible-stop 300 ms p95 acceptance measurement.
const scenarioFields = [
  "impl", "ctxRate", "seed", "oddSplit", "pacing", "replyS", "flushAtS",
  "secondReplyDelayS", "secondReplyS", "jitterMaxMs", "jitterProfile", "startupReserve", "adaptiveRecovery",
]
const scenarioKey = (scenario) => JSON.stringify(scenarioFields.map((k) => scenario[k]))

export function continuityViolations(results, expected) {
  const violations = []
  const required = new Set(expected.map(scenarioKey))
  const seen = new Set()
  for (const { scenario, playerKind, metrics } of results) {
    const fail = (reason) => violations.push({ scenario, reason })
    const key = scenarioKey(scenario)
    if (!required.has(key) || seen.has(key)) fail("unexpected or duplicate scenario")
    seen.add(key)
    const measured = [
      metrics?.totals?.jumps, metrics?.totals?.hardGapEdges, metrics?.totals?.gapMs,
      metrics?.flush?.jumps, metrics?.residualMs, metrics?.secondReplySpanMs,
    ]
    if (measured.some((value) => !Number.isFinite(value) || value < 0) ||
        ![metrics?.reply1?.missing, metrics?.reply2?.missing].every((value) => typeof value === "boolean")) {
      fail("missing or invalid continuity measurements")
      continue
    }
    if (playerKind !== "worklet") fail("expected AudioWorklet player")
    if (metrics.reply1.missing || metrics.reply2.missing) fail("missing audible reply")
    if (metrics.totals.jumps !== 0) fail("waveform discontinuity")
    if (metrics.totals.hardGapEdges !== 0) fail("hard silence edge")
    if (metrics.totals.gapMs > 20) fail("synthetic in-reply silence exceeds 20 ms")
    if (metrics.flush.jumps !== 0) fail("interruption discontinuity")
    if (metrics.residualMs > 50) fail("old reply audible more than 50 ms after flush")
    if (metrics.secondReplySpanMs < scenario.secondReplyS * 1000 - 50) fail("second reply truncated")
  }
  if (!results.length || results.length !== expected.length || seen.size !== required.size) {
    violations.push({ reason: "incomplete matrix" })
  }
  return violations
}
