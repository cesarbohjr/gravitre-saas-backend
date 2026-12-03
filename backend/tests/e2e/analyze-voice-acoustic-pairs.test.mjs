import { test } from 'node:test'
import assert from 'node:assert/strict'
import { scoreVoiceAcousticPairs } from './analyze-voice-acoustic-pairs.mjs'

const fake = () => ({
  schema: 1, sourceSha: 'a'.repeat(40), protocolDigest: 'b'.repeat(64), scope: 'offline',
  pairs: ['speakerphone', 'headset'].map(route => ({
    id: route, route, playbackDigest: 'a'.repeat(64), configurationDigest: 'c'.repeat(64),
    arms: ['baseline', 'candidate'].flatMap(mode =>
      ['echo-only', 'directed-overlap'].map(truth => ({
        mode, truth, playbackDigest: 'a'.repeat(64), configurationDigest: 'c'.repeat(64),
        clock: 'aligned-render', traceContinuous: true, windowEndMs: 1200,
        truthReferenceDigest: (truth === 'echo-only' ? 'd' : 'e').repeat(64),
        truthSource: 'independent-reference',
        effectiveCapture: { echoCancellation: true, noiseSuppression: true, autoGainControl: false,
          sampleRate: 48000, channelCount: 1, latencySeconds: 0.01 },
        speechOnsetMs: truth === 'echo-only' ? null : 200,
        duckMs: truth === 'echo-only' ? null : 280,
        attenuationMs: truth === 'echo-only' ? null : 340, unduckMs: null, hardCutMs: truth === 'echo-only' ? null : 480,
        replacementMs: truth === 'echo-only' ? null : 560, workCancelled: false,
      }))),
  })),
})
test('produces separate per-route baseline and candidate onset and replacement metrics', () => {
  const r = scoreVoiceAcousticPairs(fake())
  assert.equal(r.promotionEligible, false)
  assert.equal(r.pairCount, 2)
  assert.equal(r.byRoute.headset.baseline.hardCutLatencyMsP95, 280)
  assert.equal(r.byRoute.speakerphone.candidate.replacementLatencyMsP95, 360)
  assert.equal(r.byRoute.speakerphone.candidate.echoFalseDucks, 0)
})
test('counts false duck, false cut and undesired work cancellation separately', () => {
  const x = fake()
  Object.assign(x.pairs[0].arms[2], { duckMs: 200, attenuationMs: 260, unduckMs: 400, hardCutMs: 330, workCancelled: true })
  const r = scoreVoiceAcousticPairs(x).byRoute.speakerphone
  assert.equal(r.baseline.echoFalseDucks, 0)
  assert.equal(r.candidate.echoFalseDucks, 1)
  assert.equal(r.candidate.echoAudibleDips, 1)
  assert.equal(r.candidate.echoFalseHardCuts, 1)
  assert.equal(r.candidate.echoWorkCancels, 1)
  assert.equal(r.candidate.echoRestoreMsP95, 200)
})
test('never hides a directed interruption that was missed or cut before speech', () => {
  const x = fake()
  Object.assign(x.pairs[0].arms[3], { hardCutMs: null, replacementMs: null })
  Object.assign(x.pairs[1].arms[3], { hardCutMs: 180 })
  const r = scoreVoiceAcousticPairs(x).byRoute
  assert.equal(r.speakerphone.candidate.directedMissedHardCuts, 1)
  assert.equal(r.speakerphone.candidate.hardCutLatencyMsP95, null)
  assert.equal(r.headset.candidate.directedPrematureActions, 1)
  assert.equal(r.headset.candidate.directedMissedHardCuts, 1)
})
test('rejects missing route, duplicate arm and changed playback or effective capture', () => {
  for (const change of [
    x => x.pairs.pop(),
    x => x.pairs[0].arms[1] = x.pairs[0].arms[0],
    x => x.pairs[0].arms[1].playbackDigest = 'f'.repeat(64),
    x => x.pairs[0].arms[1].effectiveCapture.echoCancellation = false,
    x => x.pairs[0].arms[1].truthReferenceDigest = 'f'.repeat(64),
  ]) { const x = fake(); change(x); assert.throws(() => scoreVoiceAcousticPairs(x)) }
})
test('rejects untrusted labels, incomplete clocks and incomparable onset windows', () => {
  for (const change of [
    a => a.truthSource = 'detector-output',
    a => a.unduckMs = 100,
    a => a.attenuationMs = 100,
    a => a.windowEndMs = 1300,
    a => a.traceContinuous = false,
    a => a.speechOnsetMs = 950,
    a => a.effectiveCapture.latencySeconds = undefined,
  ]) { const x = fake(); change(x.pairs[1].arms[1]); assert.throws(() => scoreVoiceAcousticPairs(x)) }
})
