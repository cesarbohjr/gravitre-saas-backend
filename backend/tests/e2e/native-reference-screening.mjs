// Synthetic reference evidence only. Never use this to certify device playout.
const finite = value => typeof value === "number" && Number.isFinite(value)
const bounded = (value, lo, hi = Infinity) => finite(value) && value >= lo && value <= hi
const rows = value => Array.isArray(value) ? value : []

export function screenNativeReferenceTrial(t) {
  const local = rows(t.localSamples)
  const stats = rows(t.stats)
  const inbound = rows(t.inbound)
  const server = rows(t.server)
  return [
    ...(t.error ? [String(t.error)] : []),
    ...(!local.some(s => s.rms > .015) ? ["missing local input"] : []),
    ...(!stats.some(s => s.type === "outbound-rtp" && s.packetsSent > 0) ? ["missing outbound RTP"] : []),
    ...(!server.some(s => s.boundary === "server_input") ? ["missing server input"] : []),
    ...(!server.some(s => s.boundary === "server_output") ? ["missing server output"] : []),
    ...(!inbound.some(s => s.packetsReceived > 0) ? ["missing RTP"] : []),
    ...(!bounded(t.firstAudioMs, 0, 2000) || !bounded(t.secondAudioMs, 0, 2000) ? ["missing or invalid onset"] : []),
    ...(!(t.clockSync?.rttMs > 0) || !finite(t.clockSync?.rttMs) ||
      !finite(t.interruptPerfMs) || !server.some(s => s.boundary === "producer_cancelled") ||
      !server.some(s => s.boundary === "interrupt_forwarded") ? ["missing cancellation trace"] : []),
    ...(t.oldToneAfterSecond === true ? ["cross-reply audio"] :
      t.oldToneAfterSecond !== false ? ["missing cross-reply measurement"] : []),
    ...(!bounded(t.interruptResidualMs, 0) ? ["missing or invalid interruption residual"] :
      t.interruptResidualMs > 300 ? ["synthetic interruption exceeds 300 ms screening bound"] : []),
    ...(!bounded(t.secondToneSpanMs, 0) ? ["missing or invalid second-tone duration"] :
      t.secondToneSpanMs < 1500 ? ["incomplete second tone"] : []),
    ...(!bounded(t.secondGapMs, 0) ? ["missing or invalid second-tone gap"] :
      t.secondGapMs > 100 ? ["synthetic tone gap exceeds 100 ms screening bound"] : []),
  ]
}

export function nativeReferenceTiming(t) {
  const server = rows(t.server)
  const event = (boundary, marker) => {
    const matches = server.filter(e => e.boundary === boundary && (marker === undefined || e.marker === marker))
    return matches.length === 1 && finite(matches[0].monotonicMs) ? matches[0].monotonicMs : null
  }
  const marker = event("marker_committed", 2)
  const cancelled = event("producer_cancelled")
  const clear = event("track_interrupt_after_native")
  const delta = (end, start) => finite(end) && finite(start) && end >= start ? end - start : null
  const offset = t.clockSync?.offsetMs
  const uncertainty = t.clockSync?.uncertaintyMs
  return {
    // Cross-clock input estimate; do not subtract it from audio-clock metrics.
    inputToMarkerEstimateMs: finite(marker) && finite(offset) && bounded(uncertainty, 0) ?
      delta(marker - offset, t.interruptPerfMs) : null,
    clockUncertaintyMs: bounded(uncertainty, 0) ? uncertainty : null,
    markerToProducerCancelMs: delta(cancelled, marker),
    producerCancelToNativeClearMs: delta(clear, cancelled),
    browserResidualMs: bounded(t.interruptResidualMs, 0) ? t.interruptResidualMs : null,
  }
}

export function summarizeNativeReferenceTiming(trials) {
  const fields = ["inputToMarkerEstimateMs", "clockUncertaintyMs", "markerToProducerCancelMs",
    "producerCancelToNativeClearMs", "browserResidualMs"]
  const measured = trials.map(nativeReferenceTiming)
  return Object.fromEntries(fields.map(field => {
    const values = measured.map(row => row[field]).filter(finite).sort((a, b) => a-b)
    const q = p => values.length ? values[Math.ceil(values.length*p)-1] : null
    return [field, { observations: values.length, p50: q(.5), p95: q(.95) }]
  }))
}
