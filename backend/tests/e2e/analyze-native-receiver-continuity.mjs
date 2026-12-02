// Offline, synthetic-only attribution. Browser callback times do not identify
// exact samples; adjacent tap windows are corroboration, not causality proof.
import { readFileSync, writeFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'

const RATE = 48 // frames per millisecond at the fixed 48 kHz fixture rate
const WINDOW = 240 // classifier input and delayed output window, in frames
const CALLBACK = 1024
const knownNext = s => s.newEnergy > .015 && s.newEnergy > 2*s.oldEnergy
const overlap = (lo, hi, start, end) => lo < end && hi > start
const round = n => Math.round(n * 1000) / 1000

export function attributeTrial(t) {
  if (!Array.isArray(t.samples) || !Array.isArray(t.preGateSamples) ||
      !Array.isArray(t.workletSamples) || !t.preGateSamples.length || !t.workletSamples.length || !Number.isFinite(t.interrupt) ||
      !Number.isFinite(t.secondGapMs)) throw Error('Missing browser or paired tap evidence')
  const browser = t.samples.filter(s => s.t >= t.interrupt && knownNext(s))
  if (browser.length < 2) throw Error('Missing second-reply samples')
  let worst = { start: 0, end: 0, gap: 0 }
  for (let i = 1; i < browser.length; i++) {
    const start = browser[i-1].t * RATE + CALLBACK, end = browser[i].t * RATE
    if (end-start > worst.gap) worst = { start, end, gap: end-start }
  }
  if (Math.abs(worst.gap / RATE - t.secondGapMs) > .001) throw Error('Callback gap does not reconcile')
  const taps = (samples, lo, hi) => {
    const nearby = samples.filter(s => overlap(lo,hi,s.startFrame,s.endFrameExclusive))
    if (nearby.some(s => s.sampleRate !== 48000 || !Number.isSafeInteger(s.startFrame) ||
        !Number.isSafeInteger(s.endFrameExclusive) || s.endFrameExclusive <= s.startFrame)) throw Error('Invalid tap frame bounds')
    return { windows: nearby.length, qualifying: nearby.filter(knownNext).length }
  }
  const pad = CALLBACK // one callback block is a correlation envelope only
  const associated = (t.gateClassifications ?? []).filter(e =>
    e.phase === 'postRelease' && e.generation === 2 && e.accepted === 0 &&
    Number.isSafeInteger(e.frame) && overlap(worst.start-pad, worst.end+pad,e.frame+1,e.frame+1+WINDOW))
    .map(e => ({ reason: e.reason, outputStartFrame: e.frame+1,
      outputEndFrameExclusive: e.frame+1+WINDOW, old: e.full?.old ?? null, next: e.full?.next ?? null }))
  return { repeat: t.repeat, receiverGate: t.receiverGate, callbackGapMs: round(worst.gap/RATE),
    callbackGapFrames: [round(worst.start),round(worst.end)],
    preGate: taps(t.preGateSamples,worst.start,worst.end),
    postGate: taps(t.workletSamples,worst.start,worst.end),
    rejectedWindowsNearGap: associated,
  }
}

export function analyze(data, sha) {
  if (!/^[0-9a-f]{40}$/.test(sha ?? '') || data.sourceSha !== sha || data.synthetic !== true ||
      !Array.isArray(data.trials) || data.trials.length !== 40) throw Error('Missing exact 40-trial synthetic evidence')
  const seen = new Set()
  for (const t of data.trials) {
    const key = `${t.repeat}:${t.receiverGate}`
    if (!Number.isInteger(t.repeat) || t.repeat < 1 || t.repeat > 20 ||
        typeof t.receiverGate !== 'boolean' || seen.has(key) || t.error) throw Error('Invalid matched receiver pair')
    seen.add(key)
  }
  const rows = data.trials.map(attributeTrial)
  return { sourceSha: sha, syntheticOnly: true, promotionEligible: false,
    method: 'Largest callback gap; overlapping worklet tap windows; rejected-window correlation within one callback block',
    pairs: Array.from({length:20},(_,i) => rows.filter(r => r.repeat === i+1)),
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [input, sha, output] = process.argv.slice(2)
  if (!input || !output) throw Error('Usage: analyzer INPUT.json EXACT_SHA OUTPUT.json')
  writeFileSync(output, JSON.stringify(analyze(JSON.parse(readFileSync(input,'utf8')),sha),null,2)+'\n')
}
