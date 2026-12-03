import { chromium } from 'playwright'
import { writeFileSync } from 'node:fs'
import { analyzeNativeSourceClock } from './analyze-native-source-clock.mjs'
import { analyzeNativeLatencyStages } from './analyze-native-latency-stages.mjs'

const browser = await chromium.launch({
  executablePath: process.env.GRAVITRE_CHROMIUM_PATH || undefined,
  args: ['--autoplay-policy=no-user-gesture-required'],
})
const repeats = Number(process.env.GRAVITRE_LOCAL_REPEATS || 10)
if (!Number.isInteger(repeats) || repeats < 1 || repeats > 10) throw Error('invalid repeat count')
const trials = []
const splitTrial = process.env.GRAVITRE_SPLIT_TRIAL === "1"
try {
  for (let repeat = 1; repeat <= repeats; repeat++) {
    for (const senderClear of repeat % 2 ? [false, true] : [true, false]) {
      const page = await browser.newPage()
      try {
        await page.goto('http://127.0.0.1:8797/')
        await page.waitForFunction(() => typeof window.runReference === 'function')
        const result = await page.evaluate(({arm,splitTrial}) => window.runReference({
          chunkMs: 10, targetMs: 0, senderClear: splitTrial || arm, splitReply: splitTrial && arm,
          alignedSourceClock: true, latencyStages: true,
        }), {arm:senderClear,splitTrial})
        const {nativeAlignedArm, nativeAlignedBins, nativeAlignedErrors, server, error, inbound, remoteTrack, beforeSync, afterSync, interrupt, interruptPerfMs, splitActive, splitError, config, replacementInbound} = result
        const clock = analyzeNativeSourceClock(nativeAlignedArm, nativeAlignedBins, nativeAlignedErrors)
        const stages = analyzeNativeLatencyStages({...result, clock})
        const markers = server.filter(x => x.boundary === 'marker_committed').map(x => x.marker)
        const nativeTraceValid = JSON.stringify(markers) === '[1,2]' &&
          server.some(x => x.boundary === 'track_interrupt_after_native') &&
          server.some(x => x.boundary === 'track_dequeue' && Math.abs(x.frequency - 1700) < 100) &&
          (!(splitTrial || senderClear) || server.some(x => x.boundary === 'track_clear' && x.depth === 0)) &&
          (!(splitTrial && senderClear) || (!splitError && splitActive &&
            config.appliedTargetMs === 0 && config.appliedReplacementTargetMs === 0 &&
            replacementInbound.length === 1 && replacementInbound[0].packetsReceived > 0 &&
            replacementInbound[0].mid === splitActive.mid &&
            server.some(x => x.boundary === 'split_route_confirmed' && x.mid === splitActive.mid) &&
            server.some(x => x.boundary === 'track_dequeue' && x.route === 'replacement' && Math.abs(x.frequency - 1700) < 100) &&
            !server.some(x => x.boundary === 'track_dequeue' && x.route === 'replacement' && Math.abs(x.frequency - 1100) < 100) &&
            !server.some(x => x.boundary === 'track_dequeue' && x.route !== 'replacement' && Math.abs(x.frequency - 1700) < 100))) &&
          inbound.some(x => x.packetsReceived > 0) && remoteTrack?.readyState === 'live'
        trials.push({repeat, senderClear:splitTrial || senderClear, arm:senderClear, splitActive, splitError, config, replacementInbound, error, clock, stages, nativeTraceValid, nativeAlignedArm,
          nativeAlignedBins, nativeAlignedErrors, server, inbound, remoteTrack, beforeSync, afterSync, interrupt, interruptPerfMs})
      } catch (e) { trials.push({repeat, senderClear, error: String(e)}) }
      finally { await page.close() }
    }
    // A graph, identity, or clock failure in either first arm stops the full
    // comparison. Preserve both failed-arm traces for triage.
    if (splitTrial && repeat === 1 &&
        trials.some(t => t.error || !t.nativeTraceValid || !t.clock?.valid || !t.stages?.valid)) break
  }
  const complete = trials.length === 2 * repeats &&
    trials.every(t => !t.error && t.nativeTraceValid && t.clock?.valid)
  const p95 = values => values.slice().sort((a,b) => a-b)[Math.ceil(.95 * values.length) - 1]
  const summaries = !complete ? null : Object.fromEntries([false, true].map(clear => {
    const rows = trials.filter(t => t.arm === clear).map(t => t.clock)
    return [splitTrial ? (clear ? "split" : "shared") : String(clear), {
      sourceToReplacementBusP95Ms: p95(rows.map(x => x.sourceToReplacementBusMs)),
      residualOldBusP95Ms: p95(rows.map(x => x.residualOldBusMs)),
      replacementInteriorGapP95Ms: p95(rows.map(x => x.replacementInteriorGapMs)),
      oldAfterReplacementTrials: rows.filter(x => x.oldAfterReplacement).length,
    }]
  }))
  const stagesComplete = complete && trials.every(t => t.stages?.valid)
  writeFileSync('native-source-clock.json', JSON.stringify({
    sourceSha: process.env.GRAVITRE_TESTED_SHA || process.env.GITHUB_SHA || null,
    browserVersion: browser.version(), synthetic: true, promotionEligible: false,
    scope: 'synthetic oscillator into SDK WebRTC to browser WebAudio bus; not physical, provider, speech or packet attribution',
    splitScope: splitTrial ? 'pre-negotiated second SDK audio track and server-confirmed receiver route; replacement bypasses the shared SDK output sink' : null,
    evidenceComplete: complete, stagesComplete, splitTrial, repeats, summaries, trials,
  }, null, 2))
  if (!stagesComplete) process.exitCode = 1
} finally { await browser.close() }
