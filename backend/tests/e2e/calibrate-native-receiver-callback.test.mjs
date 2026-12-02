import test from 'node:test'
import assert from 'node:assert/strict'
import { sampleMonoGap, runCalibration } from './calibrate-native-receiver-callback.mjs'
import { decomposeCallbackGap } from './analyze-native-receiver-continuity.mjs'

test('legacy Hann callback measurement can miss 5/10ms or expand a 15ms gap to a full callback block',()=>{
 const centered=n=>sampleMonoGap(n,(1024-n)/2)
 for(const n of [0,240,480])assert.equal(centered(n).observedGapFrames,0)
 const calibrated=centered(720)
 assert.equal(calibrated.observedGapFrames,1024)
 assert.ok(calibrated.skippedRms[0]>=.065&&calibrated.skippedRms[0]<=.068)
 assert.ok(calibrated.skippedNextEnergy[0]>0&&calibrated.skippedNextEnergy[0]<.015)
 const s=runCalibration().find(x=>x.gapFrames===720)
 assert.ok(s.gapCounts[0]>0 && s.gapCounts[1024]>0)
 assert.equal(s.gapCounts[0]+s.gapCounts[1024],s.offsetCount)
})

test('a measured callback cadence slip is not a skipped-tone block',()=>{
 const tone={newEnergy:.17,oldEnergy:0,rms:.12}
 const d=decomposeCallbackGap([{t:0,...tone},{t:24,...tone}],0)
 assert.equal(d.skipped.length,0)
 assert.equal(d.cadenceFrames,128)
 assert.throws(()=>decomposeCallbackGap([{t:24,...tone},{t:0,...tone}],0),/timing/)
})
