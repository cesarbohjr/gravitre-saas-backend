import test from 'node:test'
import assert from 'node:assert/strict'
import { analyzeNativeLatencyStages as analyze } from './analyze-native-latency-stages.mjs'
const sync = at => Array.from({length:5}, (_,i) => ({
  before:at + i*3, after:at + i*3 + 2, server:at + i*3 + 2001,
}))
const fixture = () => ({
  clock:{valid:true, markerFrame:48000, sampleRate:48000, resolutionMs:10, sourceToReplacementBusMs:370},
  interrupt:1000, interruptPerfMs:2000, beforeSync:sync(600), afterSync:sync(3000),
  server:[
    {boundary:'server_input',frequency:440,monotonicMs:4040},
    {boundary:'server_input',frequency:800,monotonicMs:4070},
    {boundary:'server_input',frequency:800,monotonicMs:4090},
    {boundary:'marker_committed',marker:2,monotonicMs:4110},
    {boundary:'server_output',generation:2,frequency:1700,monotonicMs:4111},
    {boundary:'track_dequeue',frequency:1700,monotonicMs:4120},
  ],
})
test('decomposes elapsed time without claiming packet or physical attribution',()=>{
  const r=analyze(fixture())
  assert.equal(r.valid,true)
  assert.equal(r.serverConfirmationMs,40)
  assert.equal(r.serverCommitToReplacementDequeueMs,10)
  assert.equal(r.clockOffsetWidthMs,2)
  for (const [bound, expected] of [[r.sourceToFirstDecodedInput,70],[r.dequeueToBrowserBus,250]]) {
    assert.ok(bound.lowMs < expected && bound.highMs > expected)
  }
})
test('rejects missing after clock, drift, and expensive probes',()=>{
  const r=fixture()
  assert.equal(analyze({...r,afterSync:[]}).valid,false)
  assert.equal(analyze({...r,afterSync:r.afterSync.map(x=>({...x,server:x.server+15}))}).valid,false)
  assert.equal(analyze({...r,beforeSync:r.beforeSync.map(x=>({...x,after:x.after+25}))}).valid,false)
})
test('rejects missing aligned source, competing commits and reversed stages',()=>{
  const r=fixture()
  assert.equal(analyze({...r,interrupt:900}).valid,false)
  assert.equal(analyze({...r,server:[...r.server, r.server[3]]}).valid,false)
  assert.equal(analyze({...r,server:r.server.slice(0,-1)}).valid,false)
})
