// Provider-free synthetic evidence classifier. Stage names indicate only the
// first missing witness, not a root cause (e.g. no RTP does not diagnose ICE).
const rows = value => Array.isArray(value) ? value : []
const nonnegative = value => Number.isFinite(value) && value >= 0

export function screenNativeReference(trial) {
  const witnesses = [
    ["local_input", rows(trial.localSamples).some(s => Number.isFinite(s?.rms) && s.rms > .015)],
    ["outbound_rtp", rows(trial.stats).some(s => s?.type === "outbound-rtp" && Number.isSafeInteger(s.packetsSent) && s.packetsSent > 0)],
    ["server_input", rows(trial.server).some(s => s?.boundary === "server_input")],
    ["server_output", rows(trial.server).some(s => s?.boundary === "server_output")],
    ["inbound_rtp", rows(trial.inbound).some(s => Number.isSafeInteger(s?.packetsReceived) && s.packetsReceived > 0)],
    ["rendered_onset", [trial.firstAudioMs, trial.secondAudioMs].every(v => nonnegative(v) && v <= 2000)],
  ]
  const missing = witnesses.filter(([, present]) => !present).map(([stage]) => stage)
  const failures = trial.error ? ["trial_error"] : []
  failures.push(...missing.map(stage => "missing_" + stage))
  const hasBoundary = name => rows(trial.server).some(s => s?.boundary === name)
  if (!(nonnegative(trial.clockSync?.rttMs) && trial.clockSync.rttMs > 0)
      || !nonnegative(trial.interruptPerfMs)
      || !hasBoundary("producer_cancelled") || !hasBoundary("interrupt_forwarded")) {
    failures.push("missing_cancellation_trace")
  }
  if (typeof trial.oldToneAfterSecond !== "boolean") failures.push("reply_attribution_unproven")
  else if (trial.oldToneAfterSecond) failures.push("cross_reply_audio")
  if (!nonnegative(trial.interruptResidualMs)) failures.push("interrupt_residual_unmeasured")
  else if (trial.interruptResidualMs > 300) failures.push("interrupt_residual_over_screening_bound")
  if (!nonnegative(trial.secondToneSpanMs)) failures.push("second_tone_span_unmeasured")
  else if (trial.secondToneSpanMs < 1500) failures.push("incomplete_second_tone")
  if (!nonnegative(trial.secondGapMs)) failures.push("second_tone_gap_unmeasured")
  else if (trial.secondGapMs > 100) failures.push("second_tone_gap_over_screening_bound")
  return {
    passed: failures.length === 0,
    firstMissingWitness: missing[0] ?? null,
    failures,
    evidenceScope: "synthetic_browser_transport_screening",
    promotionEligible: false,
  }
}
