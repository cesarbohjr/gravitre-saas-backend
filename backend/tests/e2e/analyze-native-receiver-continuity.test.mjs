import test from 'node:test'
import assert from 'node:assert/strict'
import { analyze, attributeTrial } from './analyze-native-receiver-continuity.mjs'
const a = { newEnergy:.17,oldEnergy:0 }
const tap = (start,end,next=true) => ({startFrame:start,endFrameExclusive:end,sampleRate:48000,...(next?a:{newEnergy:0,oldEnergy:0})})
function fixture() {
  return { repeat:1,receiverGate:true,interrupt:0,secondGapMs:10,
    samples:[{t:10,...a},{t:20,newEnergy:0,oldEnergy:0},{t:10+(1024+480)/48,...a}],
    preGateSamples:[tap(1504,1984)],workletSamples:[tap(1504,1984,false)],
    gateClassifications:[{generation:2,phase:'postRelease',accepted:0,frame:1503,reason:'mixed',full:{old:.02,next:.08}},
      {generation:2,phase:'preRelease',accepted:0,frame:1503,reason:'mixed'},
      {generation:2,phase:'postRelease',accepted:240,frame:1503,reason:'ambiguous'}],
  }
}
test('joins the gap to tap and rejected-window evidence without counting pre-release or rescued audio',()=>{
 const a=attributeTrial(fixture())
 assert.equal(a.callbackGapMs,10)
 assert.deepEqual(a.preGate,{windows:1,qualifying:1})
 assert.deepEqual(a.postGate,{windows:1,qualifying:0})
 assert.deepEqual(a.rejectedWindowsNearGap,[{reason:'mixed',outputStartFrame:1504,outputEndFrameExclusive:1744,old:.02,next:.08}])
})
test('rejects mismatched gap and unpaired or stale artifacts',()=>{
 assert.throws(()=>attributeTrial({...fixture(),secondGapMs:9}),/reconcile/)
 const sha='a'.repeat(40),trials=Array.from({length:40},(_,i)=>({...fixture(),repeat:i%20+1,receiverGate:i<20}))
 assert.equal(analyze({sourceSha:sha,synthetic:true,trials},sha).pairs.length,20)
 assert.throws(()=>analyze({sourceSha:'b'.repeat(40),synthetic:true,trials},sha),/exact/)
 trials[39]=trials[0]
 assert.throws(()=>analyze({sourceSha:sha,synthetic:true,trials},sha),/matched/)
})

test('exact render audit counts only muted portions of next-bearing rejected windows',()=>{
 const t=fixture()
 t.config={frameAudit:true}
 t.gateSnapshots=[{renderStats:{frameDiscontinuities:0},frameAudit:{truncated:false,renderedThroughFrame:1744,rows:[
   {phase:'postRelease',generation:2,reason:'mixed',inputStartFrame:1264,inputEndFrameExclusive:1504,
    outputStartFrame:1504,outputEndFrameExclusive:1744,old:.02,next:.08,admittedMask:0}
 ]}}]
 // Keep one matching classifier event for the actual input window.
 t.gateClassifications=t.gateClassifications.slice(0,1)
 const actual=attributeTrial(t).frameAudit
 assert.deepEqual(actual,{observations:1,rejectedNextBearingFrames:240,longestRejectedNextBearingMs:5,
   exactSuppression:[{startFrame:1504,endFrameExclusive:1744}]})
 const original=t.gateSnapshots[0].frameAudit.rows.splice(0,1)[0]
 assert.throws(()=>attributeTrial(t),/Missing completed/)
 t.gateSnapshots[0].frameAudit.rows.push(original)
 t.gateSnapshots[0].frameAudit.rows[0].outputEndFrameExclusive+=1
 assert.throws(()=>attributeTrial(t),/reconcile/)
 t.gateSnapshots[0].frameAudit.truncated=true
 assert.throws(()=>attributeTrial(t),/incomplete/)
})
