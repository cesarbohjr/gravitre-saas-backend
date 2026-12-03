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
  const source = [], old = [], replacement = []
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
    if (tone(taps[0], 'oldEnergy', 'newEnergy')) source.push(start)
    if (tone(taps[1], 'oldEnergy', 'newEnergy')) old.push(start)
    if (tone(taps[1], 'newEnergy', 'oldEnergy')) replacement.push(start)
  }
  // Consecutive bins establish a real pulse, not a one-bin transient.
  const markerFrame = source.find((f, i) => source[i + 1] === f + width)
  if (markerFrame === undefined || source.some((f, i) => i && f !== source[i - 1] + width)) {
    return reject('missing or ambiguous source marker')
  }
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
  return {valid: true, markerFrame, firstReplacementFrame: firstReplacement,
    sourceToReplacementBusMs: ms(firstReplacement - markerFrame),
    residualOldBusMs: ms(Math.max(0, lastOld + width - markerFrame)),
    oldAfterReplacement: old.some(f => f >= firstReplacement),
    replacementInteriorGapMs: ms(Math.max(0, ...replacement.slice(1).map((f, i) => f - replacement[i] - width))),
    resolutionMs: ms(width), postReplacementObservationMs: ms(lastMeasuredEnd - firstReplacement)}
}
