/** Validate and score paired onset-screen evidence. Does not certify Voice. */
import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'

const sha = /^[0-9a-f]{40}$/
const digest = /^[0-9a-f]{64}$/
const modes = ['baseline', 'candidate']
const truths = ['echo-only', 'directed-overlap']
const routes = ['speakerphone', 'headset']
const requiredSettings = ['echoCancellation', 'noiseSuppression', 'autoGainControl']
const check = (condition, reason) => { if (!condition) throw new Error(reason) }
const number = (x, min, max) => Number.isFinite(x) && x >= min && x <= max
const p95 = values => values.length
  ? values.slice().sort((a, b) => a - b)[Math.ceil(values.length * .95) - 1]
  : null

export function scoreVoiceAcousticPairs(input) {
  check(input?.schema === 1 && ['physical', 'offline'].includes(input.scope), 'invalid evidence scope')
  check(sha.test(input.sourceSha) && digest.test(input.protocolDigest), 'missing source or protocol identity')
  check(Array.isArray(input.pairs) && input.pairs.length, 'no pairs')
  const seen = new Set()
  const seenRoutes = new Set()
  const results = {}
  for (const pair of input.pairs) {
    check(typeof pair.id === 'string' && pair.id && !seen.has(pair.id), 'duplicate or missing pair')
    seen.add(pair.id)
    check(routes.includes(pair.route) && digest.test(pair.playbackDigest)
      && digest.test(pair.configurationDigest), 'missing matched route or playback proof')
    seenRoutes.add(pair.route)
    check(Array.isArray(pair.arms) && pair.arms.length === 4, 'a pair needs four arms')
    const distinct = new Set()
    const truthReferences = new Map()
    let sharedSettings = null
    let sharedWindowEnd = null
    for (const arm of pair.arms) {
      check(modes.includes(arm.mode) && truths.includes(arm.truth), 'unexpected arm')
      const key = arm.mode + '/' + arm.truth
      check(!distinct.has(key), 'duplicate arm')
      distinct.add(key)
      const s = arm.effectiveCapture
      check(s && requiredSettings.every(k => typeof s[k] === 'boolean')
        && Number.isInteger(s.sampleRate) && number(s.sampleRate, 8000, 192000)
        && Number.isInteger(s.channelCount) && number(s.channelCount, 1, 8)
        && (s.latencySeconds === null || number(s.latencySeconds, 0, 10)), 'effective mic settings missing')
      // Field order and optional identifying device fields do not affect matching.
      const canonical = JSON.stringify([...requiredSettings.map(k => s[k]), s.sampleRate, s.channelCount, s.latencySeconds])
      sharedSettings ??= canonical
      check(canonical === sharedSettings && arm.configurationDigest === pair.configurationDigest
        && arm.playbackDigest === pair.playbackDigest, 'pair configuration or playback mismatch')
      check(arm.clock === 'aligned-render' && number(arm.windowEndMs, 500, 10000)
        && arm.traceContinuous === true, 'unaligned or incomplete observation')
      check(digest.test(arm.truthReferenceDigest) && arm.truthSource === 'independent-reference', 'missing independent truth')
      const positive = arm.truth === 'directed-overlap'
      check(!truthReferences.has(arm.truth) || truthReferences.get(arm.truth) === arm.truthReferenceDigest, 'truth reference changed between modes')
      truthReferences.set(arm.truth, arm.truthReferenceDigest)
      const end = arm.windowEndMs
      sharedWindowEnd ??= end
      check(end === sharedWindowEnd, 'observation window differs within pair')
      const onset = arm.speechOnsetMs
      check(positive ? number(onset, 0, end - 500) : onset === null, 'speech onset does not match truth or window')
      for (const name of ['duckMs','attenuationMs','unduckMs','hardCutMs','replacementMs']) {
        check(arm[name] === null || number(arm[name], 0, end), 'invalid event clock')
      }
      check(arm.attenuationMs === null || (arm.duckMs !== null && arm.attenuationMs >= arm.duckMs), 'invalid rendered attenuation order')
      check(arm.unduckMs === null || (arm.duckMs !== null && arm.unduckMs >= arm.duckMs), 'invalid restore order')
      check(arm.replacementMs === null || (arm.hardCutMs !== null && arm.replacementMs >= arm.hardCutMs), 'invalid replacement order')
      check(typeof arm.workCancelled === 'boolean', 'missing server work state')
      const slot = (results[pair.route] ??= {})[arm.mode] ??= {
        echoTrials: 0, echoFalseDucks: 0, echoFalseHardCuts: 0, echoWorkCancels: 0,
        echoUnrestoredDucks: 0, echoAudibleDips: 0, echoRestoreMs: [], directedTrials: 0, directedMissedHardCuts: 0,
        directedPrematureActions: 0, duckLatencyMs: [], attenuationLatencyMs: [], hardCutLatencyMs: [], replacementLatencyMs: [],
      }
      if (!positive) {
        slot.echoTrials++
        if (arm.duckMs !== null) {
          slot.echoFalseDucks++
          if (arm.unduckMs === null) slot.echoUnrestoredDucks++
          else slot.echoRestoreMs.push(arm.unduckMs - arm.duckMs)
        }
        if (arm.attenuationMs !== null) slot.echoAudibleDips++
        if (arm.hardCutMs !== null) slot.echoFalseHardCuts++
        if (arm.workCancelled) slot.echoWorkCancels++
        continue
      }
      slot.directedTrials++
      if ([arm.duckMs, arm.hardCutMs].some(x => x !== null && x < onset)) slot.directedPrematureActions++
      if (arm.hardCutMs === null || arm.hardCutMs < onset) slot.directedMissedHardCuts++
      for (const [name, samples] of [['duckMs', 'duckLatencyMs'], ['attenuationMs', 'attenuationLatencyMs'], ['hardCutMs', 'hardCutLatencyMs'], ['replacementMs', 'replacementLatencyMs']]) {
        if (arm[name] !== null && arm[name] >= onset) slot[samples].push(arm[name] - onset)
      }
    }
    check(new Set(truthReferences.values()).size === truths.length, 'echo and directed references are not distinct')
  }
  check(routes.every(route => seenRoutes.has(route)), 'speakerphone and headset controls both required')
  const byRoute = Object.fromEntries(Object.entries(results).map(([route, groups]) => [route,
    Object.fromEntries(Object.entries(groups).map(([mode, counts]) => [mode,
      Object.fromEntries(Object.entries(counts).flatMap(([metric, value]) => Array.isArray(value)
        ? [[metric + 'P95', p95(value)], [metric + 'Samples', value.length]]
        : [[metric, value]]))]))]))
  return { sourceSha: input.sourceSha, protocolDigest: input.protocolDigest, scope: input.scope,
    pairCount: seen.size, promotionEligible: false, byRoute }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  check(process.argv.length === 3, 'usage: node analyze-voice-acoustic-pairs.mjs evidence.json')
  console.log(JSON.stringify(scoreVoiceAcousticPairs(JSON.parse(readFileSync(process.argv[2], 'utf8'))), null, 2))
}
