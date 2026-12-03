// Bounded loopback estimates only. Do not infer RTP identity, physical
// playout or speech/VAD latency from synthetic PCM instrumentation.
export function analyzeNativeLatencyStages({clock, server, beforeSync, afterSync, interrupt, interruptPerfMs}) {
  const reject = reason => ({valid: false, reason})
  if (!clock?.valid || !Array.isArray(server) || !Number.isFinite(interrupt) ||
      !Number.isFinite(interruptPerfMs) || !Number.isFinite(clock.resolutionMs) ||
      !Number.isFinite(clock.markerFrame) || !Number.isFinite(clock.sampleRate) ||
      !Number.isFinite(clock.sourceToReplacementBusMs) || clock.sampleRate <= 0) {
    return reject('missing same-clock timing')
  }
  const used = []
  for (const probes of [beforeSync, afterSync]) {
    if (!Array.isArray(probes) || probes.length < 3) return reject('missing clock probes')
    const usable = probes.filter(p => [p.before, p.after, p.server].every(Number.isFinite) &&
      p.after > p.before && p.after - p.before <= 10)
    if (usable.length < 3) return reject('clock uncertainty too high')
    used.push(...usable)
  }
  if (beforeSync.some(p => p.after > interruptPerfMs) || afterSync.some(p => p.before <= interruptPerfMs)) {
    return reject('clock probes do not bracket interruption')
  }
  const lo = Math.max(...used.map(p => p.server - p.after))
  const hi = Math.min(...used.map(p => p.server - p.before))
  if (lo > hi) return reject('clock offsets disagree')
  const sourceFromCommandMs = clock.markerFrame / clock.sampleRate * 1000 - interrupt
  if (Math.abs(sourceFromCommandMs) > 20) return reject('source and command are not aligned')

  const all = (boundary, predicate) => server.filter(x => x.boundary === boundary && predicate(x))
  const commits = all('marker_committed', x => x.marker === 2)
  const emitted = all('server_output', x => x.generation === 2 && x.frequency === 1700)
  if (commits.length !== 1 || emitted.length !== 1) return reject('ambiguous server generation')
  const commit = commits[0].monotonicMs, output = emitted[0].monotonicMs
  const firstDequeue = all('track_dequeue', x => x.monotonicMs >= output && Math.abs(x.frequency - 1700) < 100)[0]
  const dequeued = firstDequeue?.monotonicMs
  const input = all('server_input', x => x.monotonicMs < commit && x.monotonicMs >= commit - 100)
  let first = commit
  for (const observation of input.reverse()) {
    if (observation.frequency <= 650 || observation.frequency >= 950 ||
        first - observation.monotonicMs > 45) break
    first = observation.monotonicMs
  }
  if (![first, commit, output, dequeued].every(Number.isFinite) ||
      first === commit || !(first < commit && commit <= output && output <= dequeued)) {
    return reject('missing or misordered decoded input and replacement')
  }
  // One 10 ms bin and two render quanta of alignment allowance. These
  // are diagnostic intervals relative to the loopback graph, not tight
  // hardware or packet-level confidence intervals.
  const allowance = clock.resolutionMs + 256 / clock.sampleRate * 1000
  const sourcePerf = interruptPerfMs + sourceFromCommandMs
  const bound = (low, high) => ({lowMs: low, highMs: high})
  const uplink = bound(first - hi - sourcePerf - allowance, first - lo - sourcePerf + allowance)
  const downlink = bound(
    sourcePerf + clock.sourceToReplacementBusMs - dequeued + lo - allowance,
    sourcePerf + clock.sourceToReplacementBusMs - dequeued + hi + allowance)
  if (uplink.highMs < 0 || downlink.highMs < 0) return reject('estimated causal order reverses')
  return {valid: true, sourceToFirstDecodedInput: uplink, serverConfirmationMs: commit - first,
    serverCommitToReplacementDequeueMs: dequeued - commit, dequeueToBrowserBus: downlink,
    clockOffsetWidthMs: hi - lo, graphAlignmentAllowanceMs: allowance}
}
