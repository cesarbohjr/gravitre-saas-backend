import test from 'node:test'
import assert from 'node:assert/strict'
import { analyze, attributeTrial, summarizeSameClockContinuity } from './analyze-native-receiver-continuity.mjs'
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

test('pairs delayed output with the corresponding input bins without browser callbacks',()=>{
 const tone={...a,rms:.1},quiet={oldEnergy:0,newEnergy:0,rms:0}
 const flags=[true,true,false,true,true,true]
 const rows=flags.map((flag,i)=>({startFrame:i*240,endFrameExclusive:(i+1)*240,
   pre:flag?tone:quiet,post:[false,true,false,false,true,true][i]?tone:quiet}))
 const t={config:{sameClockContinuity:true},interrupt:0,receiverGate:true,gateEvents:[{generation:2,type:'release',frame:239}],
   pairedSnapshot:{sampleRate:48000,width:240,complete:true,truncated:false,rows}}
 const x=summarizeSameClockContinuity(t)
 assert.deepEqual(x.upstreamNoTone,{bins:1,longestMs:5})
 assert.deepEqual(x.downstreamNoTone,{bins:2,longestMs:10})
 assert.deepEqual(x.downstreamOnlyNoTone,{bins:1,longestMs:5})
 assert.equal(x.delayFrames,240)
 t.pairedSnapshot.rows.splice(3,1)
 assert.throws(()=>summarizeSameClockContinuity(t),/Invalid same-clock/)
})

test('requires complete, untruncated paired evidence and an agreeing bypass control',()=>{
 const tone={...a,rms:.1},quiet={oldEnergy:0,newEnergy:0,rms:0}
 const rows=[tone,quiet,tone].map((v,i)=>({startFrame:i*240,endFrameExclusive:(i+1)*240,pre:v,post:v}))
 const t={config:{sameClockContinuity:true},receiverGate:false,interrupt:0,
   pairedSnapshot:{sampleRate:48000,width:240,complete:true,truncated:false,rows}}
 assert.equal(summarizeSameClockContinuity(t).downstreamOnlyNoTone.bins,0)
 rows[1].pre=tone
 assert.throws(()=>summarizeSameClockContinuity(t),/bypass/)
 t.pairedSnapshot.truncated=true
 assert.throws(()=>summarizeSameClockContinuity(t),/incomplete/)
})

test('attributes only rendered rejected halves that intersect each lost-tone bin',()=>{
 const tone={...a,rms:.1},quiet={oldEnergy:0,newEnergy:0,rms:0}
 const rows=Array.from({length:9},(_,i)=>({startFrame:i*240,endFrameExclusive:(i+1)*240,
   pre:tone,post:[2,3,4,5,6].includes(i)?quiet:tone}))
 const auditRows=[
   {outputStartFrame:420,admittedMask:0,reason:'mixed'},
   {outputStartFrame:660,admittedMask:1,reason:'ambiguous'},
   {outputStartFrame:900,admittedMask:0,reason:'mixed'},
   {outputStartFrame:1140,admittedMask:0,reason:'mixed'},
 ].map(r=>({...r,generation:2,phase:'postRelease',inputStartFrame:r.outputStartFrame-240,
   inputEndFrameExclusive:r.outputStartFrame,outputEndFrameExclusive:r.outputStartFrame+240,old:.02,next:.08}))
 const frameAudit={truncated:false,renderedThroughFrame:2400,rows:auditRows}
 const t={config:{sameClockContinuity:true,frameAudit:true},interrupt:0,receiverGate:true,
   gateEvents:[{generation:2,type:'release',frame:239}],
   gateSnapshots:[{renderStats:{frameDiscontinuities:0},frameAudit}],
   gateClassifications:auditRows.map(r=>({frame:r.inputEndFrameExclusive-1,phase:r.phase,generation:r.generation,
     reason:r.reason,full:{old:r.old,next:r.next},accepted:r.admittedMask?120:0})),
   pairedSnapshot:{sampleRate:48000,width:240,complete:true,truncated:false,rows}}
 const result=summarizeSameClockContinuity(t)
 assert.equal(result.downstreamOnlyNoTone.bins,5)
 assert.deepEqual(result.renderAttribution.bins.map(r=>r.mutedFrames),[180,180,240,180,0])
 assert.deepEqual(result.renderAttribution.bins[1].muted.map(r=>r.reason),['ambiguous','mixed'])
 assert.equal(result.renderAttribution.fullOverlapBins,1)
 assert.equal(result.renderAttribution.partialOverlapBins,3)
 assert.equal(result.renderAttribution.noRecordedOverlapBins,1)
 frameAudit.renderedThroughFrame=2000
 assert.throws(()=>summarizeSameClockContinuity(t),/exceed audited output/)
})
