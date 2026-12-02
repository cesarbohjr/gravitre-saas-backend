import {readFileSync} from 'node:fs'
import vm from 'node:vm'
import assert from 'node:assert/strict'
import {test} from 'node:test'
const source=readFileSync(new URL('./reference-generation-gate.js',import.meta.url),'utf8')
function fixture(options){
 let Proc
 const context={sampleRate:48000,currentFrame:0,AudioWorkletProcessor:class{constructor(){this.port={events:[],postMessage(m){if(m.type==='classification')(this.classifications??=[]).push(m);else if(m.type==='diagnosticSnapshot')this.snapshot=m;else this.events.push(m)}}}},registerProcessor(_,p){Proc=p}}
 vm.runInNewContext(source,context)
 const gate=new Proc(options)
 return {gate,cut(generation){gate.port.onmessage({data:{type:'cut',generation}})},render(input){const out=new Float32Array(input.length);gate.process([[input]],[[out]]);context.currentFrame+=input.length;return out}}
}
const tone=(old=0,next=0,n=240,phase=0)=>Float32Array.from({length:n},(_,i)=>old*Math.sin(2*Math.PI*1100*(i+phase)/48000)+next*Math.sin(2*Math.PI*1700*(i+phase)/48000))
const silent=x=>assert.ok(x.every(v=>v===0))
test('first generation is sample-exact without startup buffering',()=>{const f=fixture(),x=tone(.2,0,128);assert.deepEqual(f.render(x),x)})
test('mixed transition and late old frames never release or play',()=>{const f=fixture();f.cut(2);silent(f.render(tone(.04,.2)));silent(f.render(tone(.2,0)));silent(f.render(tone(0,.2)));assert.equal(f.gate.port.events.length,2);const out=f.render(tone(.04,.2));assert.deepEqual(out,tone(0,.2));silent(f.render(tone(.2,0)));silent(f.render(tone(0,.2)))})
test('first qualifying window is preserved and partial windows cannot release',()=>{const f=fixture();f.cut(2);const x=tone(0,.2);silent(f.render(x.slice(0,120)));assert.equal(f.gate.port.events.length,1);silent(f.render(x.slice(120)));assert.equal(f.gate.port.events[1].type,'release');assert.deepEqual(f.render(x),x)})
test('repeat interruption invalidates pending output and rejects stale commands',()=>{const f=fixture();f.cut(2);silent(f.render(tone(0,.2)));f.cut(3);f.cut(2);f.cut(3);silent(f.render(tone(0,.2,720)));assert.equal(f.gate.generation,3);assert.equal(f.gate.port.events.filter(e=>e.type==='release').length,1)})

test('rejected windows expose quantitative diagnostic evidence and preserve stale rejection',()=>{const f=fixture();f.cut(2);silent(f.render(tone(.04,.2)));const d=f.gate.port.classifications[0];assert.ok(d.full.old>.005);assert.equal(d.accepted,0);assert.equal(d.halves.length,0);silent(f.render(tone(0,.2)));assert.deepEqual(f.render(tone(0,.2)),tone(0,.2))})

test('diagnostics separate pre-release old signal, post-release silence and mixed audio',()=>{const f=fixture();f.cut(2);silent(f.render(tone(.2,0)));silent(f.render(tone(0,.2)));assert.deepEqual(f.render(new Float32Array(240)),tone(0,.2));silent(f.render(tone(.04,.2)));silent(f.render(new Float32Array(240)));f.gate.port.onmessage({data:{type:'snapshot'}});const s=f.gate.port.snapshot;assert.equal(s.windowCounts.preRelease.oldOnly,1);assert.equal(s.windowCounts.preRelease.valid,1);assert.equal(s.windowCounts.postRelease.silence,2);assert.equal(s.windowCounts.postRelease.mixed,1);assert.equal(s.renderStats.classifiedWindows,5);assert.equal(s.renderStats.frameDiscontinuities,0)})

test('optional audit accounts for exact rejected output, with byte-identical playback and cut fencing',()=>{
  const control=fixture(), audited=fixture({processorOptions:{frameAudit:true}})
  const clean=tone(0,.2), mixed=tone(.04,.2)
  for(const f of [control,audited])f.cut(2)
  for(const input of [clean,mixed,clean])assert.deepEqual(audited.render(input),control.render(input))
  audited.gate.port.onmessage({data:{type:'snapshot'}})
  const trace=audited.gate.port.snapshot.frameAudit
  assert.equal(trace.truncated,false)
  assert.equal(trace.rows.length,1)
  const {inputStartFrame,inputEndFrameExclusive,outputStartFrame,outputEndFrameExclusive,phase,reason,admittedMask}=trace.rows[0]
  assert.deepEqual([inputStartFrame,inputEndFrameExclusive,outputStartFrame,outputEndFrameExclusive],[240,480,480,720])
  assert.deepEqual([phase,reason,admittedMask],['postRelease','mixed',0])
  audited.render(mixed)
  audited.cut(3)
  silent(audited.render(clean))
  audited.gate.port.onmessage({data:{type:'snapshot'}})
  assert.equal(audited.gate.port.snapshot.frameAudit.rows.length,1)
})
