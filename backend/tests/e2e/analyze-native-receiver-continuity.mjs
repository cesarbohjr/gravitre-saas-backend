// Offline, synthetic-only attribution. Browser callback times do not identify
// exact samples; adjacent tap windows are corroboration, not causality proof.
import { readFileSync, writeFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { REFERENCE_CALLBACK_FRAMES as CALLBACK, hasReferenceNextTone as knownNext } from './reference-tone-observation.mjs'

const RATE = 48 // frames per millisecond at the fixed 48 kHz fixture rate
const WINDOW = 240 // classifier input and delayed output window, in frames
const overlap = (lo, hi, start, end) => lo < end && hi > start
const round = n => Math.round(n * 1000) / 1000

export function summarizeFrameAudit(trial) {
  if (!trial.config?.frameAudit) return null // Historic artifacts are still replayable.
  const snapshots = trial.gateSnapshots ?? []
  const audit = snapshots.at(-1)?.frameAudit
  if (!audit || audit.truncated !== false || !Array.isArray(audit.rows) || audit.rows.length > 128 ||
      snapshots.at(-1)?.renderStats?.frameDiscontinuities !== 0 || !Number.isSafeInteger(audit.renderedThroughFrame)) throw Error('Missing or incomplete render audit')
  const classifications = new Map((trial.gateClassifications ?? []).map(e => [e.frame,e]))
  if (classifications.size !== (trial.gateClassifications ?? []).length) throw Error('Duplicate classifier frame')
  const expected = new Set([...classifications.values()].filter(e =>
    e.generation===2 && e.frame+1+WINDOW<=audit.renderedThroughFrame).map(e=>e.frame))
  let previousEnd = -1, rejectedNextBearingFrames = 0
  const exactSuppression = []
  for (const r of audit.rows) {
    const classified = classifications.get(r.inputEndFrameExclusive-1)
    if (![r.inputStartFrame,r.inputEndFrameExclusive,r.outputStartFrame,r.outputEndFrameExclusive].every(Number.isSafeInteger) ||
        r.inputStartFrame < 0 || r.inputEndFrameExclusive !== r.inputStartFrame+WINDOW ||
        r.outputStartFrame !== r.inputEndFrameExclusive || r.outputEndFrameExclusive !== r.outputStartFrame+WINDOW ||
        r.outputStartFrame < previousEnd || !Number.isSafeInteger(r.admittedMask) || r.admittedMask<0 || r.admittedMask>3 ||
        !classified || classified.reason!==r.reason || classified.phase!==r.phase || classified.generation!==r.generation ||
        !Number.isFinite(r.old) || !Number.isFinite(r.next) || classified.full?.old!==r.old || classified.full?.next!==r.next ||
        classified.accepted!==(((r.admittedMask&1)+((r.admittedMask>>1)&1))*WINDOW/2)) {
      throw Error('Render audit does not reconcile with classifier or contiguous audio frames')
    }
    if (!expected.delete(r.inputEndFrameExclusive-1)) throw Error('Unexpected audited output window')
    previousEnd = r.outputEndFrameExclusive
    if (r.phase !== 'postRelease' || r.next <= .015 || r.admittedMask === 3) continue
    const half = WINDOW/2
    for (let i=0;i<2;i++) if (!(r.admittedMask & (1<<i))) {
      const startFrame=r.outputStartFrame+i*half, endFrameExclusive=startFrame+half
      const last=exactSuppression.at(-1)
      if(last?.endFrameExclusive===startFrame) last.endFrameExclusive=endFrameExclusive
      else exactSuppression.push({startFrame,endFrameExclusive})
      rejectedNextBearingFrames+=half
    }
  }
  if (expected.size) throw Error('Missing completed output audit windows')
  return { observations: audit.rows.length, rejectedNextBearingFrames,
    longestRejectedNextBearingMs: round(Math.max(0,...exactSuppression.map(r=>r.endFrameExclusive-r.startFrame))/RATE),
    exactSuppression }
}

// Compare matched content windows, accounting for the gate's fixed one-window
// delay after release. A bin lacking the synthetic tone is not physical silence.
export function summarizeSameClockContinuity(t, frameAudit = summarizeFrameAudit(t)) {
  if (!t.config?.sameClockContinuity) return null
  const snapshot = t.pairedSnapshot
  if (!snapshot || snapshot.sampleRate !== 48000 || snapshot.width !== WINDOW ||
      snapshot.complete !== true || snapshot.truncated !== false ||
      !Array.isArray(snapshot.rows) || snapshot.rows.length > 1600) throw Error('Missing or incomplete same-clock paired tap')
  const rows = snapshot.rows
  let end = null
  for (const row of rows) {
    if (!Number.isSafeInteger(row.startFrame) || row.startFrame < 0 || row.startFrame % WINDOW !== 0 ||
        row.endFrameExclusive !== row.startFrame+WINDOW || (end !== null && row.startFrame !== end) ||
        ![row.pre?.oldEnergy,row.pre?.newEnergy,row.pre?.rms,row.post?.oldEnergy,row.post?.newEnergy,row.post?.rms]
          .every(v => Number.isFinite(v)&&v>=0)) throw Error('Invalid same-clock paired tap frames or energy')
    end = row.endFrameExclusive
  }
  const release = t.receiverGate ? t.gateEvents?.filter(x => x.type==='release'&&x.generation===2) : []
  if (t.receiverGate && (release?.length !== 1 || !Number.isSafeInteger(release[0].frame))) throw Error('Missing paired tap release marker')
  if (!Number.isFinite(t.interrupt) || t.interrupt<0) throw Error('Missing paired tap interruption reference')
  const delay = t.receiverGate ? WINDOW : 0
  const lower = Math.max(Math.ceil(t.interrupt*RATE), t.receiverGate ? release[0].frame+1 : 0)
  const aligned = rows.flatMap((row,i) => i>=delay/WINDOW && row.startFrame>=lower ?
    [{ startFrame:row.startFrame, pre:knownNext(rows[i-delay/WINDOW].pre), post:knownNext(row.post) }] : [])
  const first = aligned.findIndex(row=>row.pre&&row.post)
  const last = aligned.findLastIndex(row=>row.pre&&row.post)
  if (first < 0 || last <= first) throw Error('Missing common second-reply window for paired continuity')
  const inside = aligned.slice(first,last+1)
  const runs = predicate => {
    let count=0, current=0, longest=0
    for(const row of inside) {
      if(predicate(row)){count++;current++;longest=Math.max(longest,current)}else current=0
    }
    return {bins:count,longestMs:round(longest*WINDOW/RATE)}
  }
  const downstream = runs(row=>row.pre&&!row.post)
  if(!t.receiverGate && (downstream.bins || inside.some(row=>!row.pre&&row.post))) throw Error('Paired bypass taps disagree')
  // Intersect exact rendered mute spans with half-open output bins. This is
  // coverage by a recorded classifier rejection, not missing-tone duration:
  // the tone measurement can fail for the whole bin on a partial overlap.
  // Quiet paths aren't audited and an uncovered bin has no inferred cause.
  let renderAttribution = null
  if (frameAudit !== null) {
    const audit = t.gateSnapshots.at(-1).frameAudit
    if (inside.at(-1).startFrame+WINDOW > audit.renderedThroughFrame) throw Error('Compared windows exceed audited output')
    const bins = inside.filter(row => row.pre && !row.post).map(({startFrame}) => {
      const endFrameExclusive = startFrame+WINDOW
      const muted = audit.rows.flatMap(r => [0,1].flatMap(i => {
        if (r.admittedMask & (1<<i)) return []
        const lo = Math.max(startFrame,r.outputStartFrame+i*WINDOW/2)
        const hi = Math.min(endFrameExclusive,r.outputStartFrame+(i+1)*WINDOW/2)
        return hi > lo ? [{ startFrame:lo,endFrameExclusive:hi,reason:r.reason,phase:r.phase }] : []
      }))
      return { startFrame,endFrameExclusive, mutedFrames:muted.reduce((n,r)=>n+r.endFrameExclusive-r.startFrame,0), muted }
    })
    renderAttribution = {
      fullOverlapBins:bins.filter(b=>b.mutedFrames===WINDOW).length,
      partialOverlapBins:bins.filter(b=>b.mutedFrames>0&&b.mutedFrames<WINDOW).length,
      noRecordedOverlapBins:bins.filter(b=>b.mutedFrames===0).length,
      bins,
    }
  }
  return { delayFrames:delay, binFrames:WINDOW, comparedBins:inside.length,
    firstOutputFrame:inside[0].startFrame, endOutputFrameExclusive:inside.at(-1).startFrame+WINDOW,
    upstreamNoTone:runs(row=>!row.pre), downstreamNoTone:runs(row=>!row.post), downstreamOnlyNoTone:downstream, renderAttribution }
}

// A skipped callback measurement means "did not meet the tone predicate",
// not "the speaker was silent". Timestamp cadence is a separate residual.
export function decomposeCallbackGap(samples, interrupt) {
  if (!Number.isFinite(interrupt) || !Array.isArray(samples)) throw Error('Missing callback evidence')
  let prior = -Infinity
  const qualified = []
  for (const [ordinal, sample] of samples.entries()) {
    if (![sample.t,sample.newEnergy,sample.oldEnergy].every(Number.isFinite) || sample.t < prior ||
        sample.newEnergy < 0 || sample.oldEnergy < 0) throw Error('Invalid callback timing or tone energy')
    prior = sample.t
    if(sample.t>=interrupt && knownNext(sample)) qualified.push({ordinal,frame:sample.t*RATE})
  }
  if (qualified.length < 2) throw Error('Missing second-reply samples')
  let worst = {start:0,end:0,gap:0,skipped:[],skippedFrames:0,cadenceFrames:0}
  for(let i=1;i<qualified.length;i++){
    const a=qualified[i-1],b=qualified[i],start=a.frame+CALLBACK,end=b.frame
    const gap=end-start
    if(gap<=worst.gap)continue
    const skipped=samples.slice(a.ordinal+1,b.ordinal)
    const skippedFrames=skipped.length*CALLBACK
    worst={start,end,gap,skipped,skippedFrames,cadenceFrames:gap-skippedFrames}
  }
  return worst
}

export function attributeTrial(t) {
  if (!Array.isArray(t.samples) || !Array.isArray(t.preGateSamples) ||
      !Array.isArray(t.workletSamples) || !t.preGateSamples.length || !t.workletSamples.length || !Number.isFinite(t.interrupt) ||
      !Number.isFinite(t.secondGapMs)) throw Error('Missing browser or paired tap evidence')
  const worst = decomposeCallbackGap(t.samples,t.interrupt)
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
  const frameAudit = summarizeFrameAudit(t)
  return { repeat: t.repeat, receiverGate: t.receiverGate, callbackGapMs: round(worst.gap/RATE),
    callbackAttribution: {
      belowThresholdBlocks:worst.skipped.length, nominalSkippedBlockMs:round(worst.skippedFrames/RATE),
      cadenceResidualMs:round(worst.cadenceFrames/RATE),
      skippedRms:worst.skipped.map(s=>Number.isFinite(s.rms)?s.rms:null),
    },
    callbackGapFrames: [round(worst.start),round(worst.end)],
    preGate: taps(t.preGateSamples,worst.start,worst.end),
    postGate: taps(t.workletSamples,worst.start,worst.end),
    rejectedWindowsNearGap: associated,
    frameAudit,
    sameClockContinuity: summarizeSameClockContinuity(t,frameAudit),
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
    method: 'Largest callback gap; overlapping worklet tap windows; rejected-window correlation within one callback block; optional same-frame paired tone measurements with exact audited mute overlap',
    pairs: Array.from({length:20},(_,i) => rows.filter(r => r.repeat === i+1)),
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [input, sha, output] = process.argv.slice(2)
  if (!input || !output) throw Error('Usage: analyzer INPUT.json EXACT_SHA OUTPUT.json')
  writeFileSync(output, JSON.stringify(analyze(JSON.parse(readFileSync(input,'utf8')),sha),null,2)+'\n')
}
