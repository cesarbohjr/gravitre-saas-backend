import assert from 'node:assert/strict'
import test from 'node:test'
import {analyzeNativeSourceClock as analyze} from './analyze-native-source-clock.mjs'

const fixture = () => Array.from({length: 140}, (_, i) => {
  const row = (oldEnergy, newEnergy) => ({
    startFrame: 480 * (i + 1), endFrameExclusive: 480 * (i + 2), sampleRate: 48000,
    oldEnergy, newEnergy,
  })
  return [row(i >= 20 && i <= 28 ? .3 : 0, 0),
    row(i >= 10 && i <= 24 ? .3 : 0, i >= 30 && i <= 123 ? .3 : 0)]
})
test('measures native loopback source and bus on one render clock', () => {
  const report = analyze(480, fixture(), [])
  assert.equal(report.valid, true)
  assert.equal(report.sourceToReplacementBusMs, 100)
  assert.equal(report.residualOldBusMs, 50)
  assert.equal(report.replacementInteriorGapMs, 0)
  assert.equal(report.oldAfterReplacement, false)
})
test('rejects an absent, late, or dropped meter quantum', () => {
  assert.equal(analyze(480, fixture(), [{}]).valid, false)
  assert.equal(analyze(480, fixture().slice(1), []).valid, false)
  const rows = fixture()
  rows.splice(20, 1)
  assert.equal(analyze(480, rows, []).valid, false)
  const absent = fixture()
  absent[12].pop()
  assert.equal(analyze(480, absent, []).valid, false)
})
test('rejects audio that is unbound, not actively interrupted, or insufficiently observed', () => {
  let rows = fixture()
  rows[19][1].newEnergy = .3
  rows[19][1].oldEnergy = 0
  assert.equal(analyze(480, rows, []).reason, 'unbound replacement tone')
  rows = fixture()
  for (let i = 17; i <= 20; i++) rows[i][1].oldEnergy = 0
  assert.equal(analyze(480, rows, []).reason, 'no existing reply at source interruption')
  assert.equal(analyze(480, fixture().slice(0, 65), []).reason, 'missing post-response observation window')
})
test('does not hide a replay or a gap after replacement starts', () => {
  const rows = fixture()
  rows[48][1].oldEnergy = .3
  rows[48][1].newEnergy = 0
  const report = analyze(480, rows, [])
  assert.equal(report.oldAfterReplacement, true)
  assert.equal(report.replacementInteriorGapMs, 10)
})
test('rejects a second source pulse and nonfinite energies', () => {
  const rows = fixture()
  rows[61][0].oldEnergy = .3
  assert.equal(analyze(480, rows, []).reason, 'missing or ambiguous source marker')
  rows[61][0].oldEnergy = Infinity
  assert.equal(analyze(480, rows, []).valid, false)
})

test('ignores isolated weak gain edges without shifting the sustained marker', () => {
  const rows = fixture()
  rows[4][0].oldEnergy = .023
  rows[11][0].oldEnergy = .03
  const report = analyze(480, rows, [])
  assert.equal(report.markerFrame, 480 * 21)
  assert.equal(report.sourcePulseBins, 9)
  assert.equal(report.weakSourceSingletons, 2)
  assert.equal(report.sourceToReplacementBusMs, 100)
})

test('rejects a second sustained pulse, a comparable singleton, or only weak edges', () => {
  let rows = fixture()
  rows[4][0].oldEnergy = rows[5][0].oldEnergy = .03
  assert.equal(analyze(480, rows, []).valid, false)
  rows = fixture()
  rows[4][0].oldEnergy = .15
  assert.equal(analyze(480, rows, []).valid, false)
  rows = fixture()
  for (let i = 20; i <= 28; i++) rows[i][0].oldEnergy = 0
  rows[4][0].oldEnergy = .023
  assert.equal(analyze(480, rows, []).valid, false)
})
