import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import vm from 'node:vm'

test('actual measurement processor bins both inputs on the same frame grid across render quanta',()=>{
 const classes=new Map()
 const c={sampleRate:48000,currentFrame:128,AudioWorkletProcessor:class{constructor(){this.port={postMessage:x=>this.snapshot=x}}},registerProcessor:(k,v)=>classes.set(k,v)}
 vm.runInNewContext(readFileSync(new URL('./reference-measurement-worklet.js',import.meta.url),'utf8'),c)
 const probe=new (classes.get('reference-paired-measurement'))()
 for(let i=0;i<6;i++){
   const pre=Float32Array.from({length:128},(_,j)=>.2*Math.sin(2*Math.PI*1700*(c.currentFrame+j)/48000))
   const post=Float32Array.from(pre,v=>v/2)
   assert.equal(probe.process([[pre],[post]],[[new Float32Array(128)]]),true)
   c.currentFrame+=128
 }
 probe.port.onmessage({data:'snapshot'})
 assert.equal(probe.snapshot.complete,true)
 assert.equal(probe.snapshot.rows.length,2)
 for(const [i,row] of probe.snapshot.rows.entries()){
   assert.equal(row.startFrame,240*(i+1))
   assert.equal(row.endFrameExclusive,row.startFrame+240)
   assert.ok(row.pre.newEnergy>.19&&row.post.newEnergy>.095)
   assert.ok(Math.abs(row.pre.rms-2*row.post.rms)<1e-7)
 }
 c.currentFrame+=128
 probe.process([[new Float32Array(128)],[new Float32Array(128)]],[[new Float32Array(128)]])
 probe.port.onmessage({data:'snapshot'})
 assert.equal(probe.snapshot.complete,false)
})
