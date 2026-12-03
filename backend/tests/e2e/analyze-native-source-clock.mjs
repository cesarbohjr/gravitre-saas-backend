// Same-clock loopback evidence. Do not label these intervals physical playback,
// human speech/VAD, packet identity or end-to-end acceptance.
export function analyzeNativeSourceClock(armFrame, bins, errors) {
  const reject = reason => ({valid: false, reason})
  if (!Number.isSafeInteger(armFrame) || armFrame < 0 ||
      !Array.isArray(bins) || bins.length === 0 || !Array.isArray(errors) || errors.length) {
    return reject('missing or failed aligned clock')
  }
  const rate = bins[0]?.[0]?.sampleRate
  if (!Number.isSafeInteger(rate) || rate < 8000 || rate > 192000) return reject('invalid sample rate')
  const width = Math.round(rate * .01)
  const tone = (row, key, other) => row[key] > .015 && row[key] > 2 * row[other]
  const sourceRuns = [], old = [], replacement = []
  for (const [i, taps] of bins.entries()) {
    if (!Array.isArray(taps) || taps.length !== 2) return reject('missing tap')
    const start = armFrame + i * width
    for (const row of taps) {
      if (!row || row.sampleRate !== rate || row.startFrame !== start ||
          row.endFrameExclusive !== start + width ||
          [row.oldEnergy, row.newEnergy].some(v => !Number.isFinite(v) || v < 0)) {
        return reject('noncontiguous or unaligned measurement')
      }
    }
    if (tone(taps[0], 'oldEnergy', 'newEnergy')) {
      const e = taps[0].oldEnergy, previous = sourceRuns.at(-1)
      if (previous?.last === start - width) {
        previous.last = start
        previous.bins++
        previous.peak = Math.max(previous.peak, e)
      } else sourceRuns.push({first: start, last: start, bins: 1, peak: e})
    }
    if (tone(taps[1], 'oldEnergy', 'newEnergy')) old.push(start)
    if (tone(taps[1], 'newEnergy', 'oldEnergy')) replacement.push(start)
  }
  // The oscillator stimulus is sustained. Single low-energy edge bins
  // from gain on/off are not a second pulse. Fail closed on two sustained
  // candidates or any competing singleton at >= half the candidate peak.
  // This is source-fixture qualification only; receiver gates are unchanged.
  const sustained = sourceRuns.filter(run => run.bins >= 2)
  if (sustained.length !== 1 ||
      sourceRuns.some(run => run.bins === 1 && run.peak >= sustained[0].peak * .5)) {
    return reject('missing or ambiguous source marker')
  }
  const markerFrame = sustained[0].first
  if (!old.some(f => f >= markerFrame - 3 * width && f <= markerFrame)) {
    return reject('no existing reply at source interruption')
  }
  if (!replacement.length || replacement[0] < markerFrame) return reject('unbound replacement tone')
  const firstReplacement = replacement[0], lastOld = old.at(-1)
  // Do not confuse an incomplete trace with no trailing/replayed old tone.
  const lastMeasuredEnd = armFrame + bins.length * width
  if (lastMeasuredEnd < firstReplacement + 50 * width ||
      lastMeasuredEnd < Math.max(lastOld, replacement.at(-1)) + 10 * width) {
    return reject('missing post-response observation window')
  }
  const ms = frames => frames * 1000 / rate
  return {valid: true, sampleRate: rate, markerFrame, firstReplacementFrame: firstReplacement,
    sourcePulseBins: sustained[0].bins, weakSourceSingletons: sourceRuns.length - 1,
    sourceToReplacementBusMs: ms(firstReplacement - markerFrame),
    residualOldBusMs: ms(Math.max(0, lastOld + width - markerFrame)),
    oldAfterReplacement: old.some(f => f >= firstReplacement),
    replacementInteriorGapMs: ms(Math.max(0, ...replacement.slice(1).map((f, i) => f - replacement[i] - width))),
    resolutionMs: ms(width), postReplacementObservationMs: ms(lastMeasuredEnd - firstReplacement)}
}
