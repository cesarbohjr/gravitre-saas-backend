import {readFileSync} from 'node:fs'
import vm from 'node:vm'
import assert from 'node:assert/strict'
import {test} from 'node:test'
const source=readFileSync(new URL('./reference-generation-gate.js',import.meta.url),'utf8')
function fixture(){
 let Proc
 const context={sampleRate:48000,currentFrame:0,AudioWorkletProcessor:class{constructor(){this.port={events:[],postMessage(m){this.events.push(m)}}}},registerProcessor(_,p){Proc=p}}
 vm.runInNewContext(source,context)
 const gate=new Proc()
 return {gate,cut(generation){gate.port.onmessage({data:{type:'cut',generation}})},render(input){const out=new Float32Array(input.length);gate.process([[input]],[[out]]);context.currentFrame+=input.length;return out}}
}
const tone=(old=0,next=0,n=240,phase=0)=>Float32Array.from({length:n},(_,i)=>old*Math.sin(2*Math.PI*1100*(i+phase)/48000)+next*Math.sin(2*Math.PI*1700*(i+phase)/48000))
const silent=x=>assert.ok(x.every(v=>v===0))
test('first generation is sample-exact without startup buffering',()=>{const f=fixture(),x=tone(.2,0,128);assert.deepEqual(f.render(x),x)})
test('mixed transition and late old frames never release or play',()=>{const f=fixture();f.cut(2);silent(f.render(tone(.04,.2)));silent(f.render(tone(.2,0)));silent(f.render(tone(0,.2)));assert.equal(f.gate.port.events.length,2);const out=f.render(tone(.04,.2));assert.deepEqual(out,tone(0,.2));silent(f.render(tone(.2,0)));silent(f.render(tone(0,.2)))})
test('first qualifying window is preserved and partial windows cannot release',()=>{const f=fixture();f.cut(2);const x=tone(0,.2);silent(f.render(x.slice(0,120)));assert.equal(f.gate.port.events.length,1);silent(f.render(x.slice(120)));assert.equal(f.gate.port.events[1].type,'release');assert.deepEqual(f.render(x),x)})
test('repeat interruption invalidates pending output and rejects stale commands',()=>{const f=fixture();f.cut(2);silent(f.render(tone(0,.2)));f.cut(3);f.cut(2);f.cut(3);silent(f.render(tone(0,.2,720)));assert.equal(f.gate.generation,3);assert.equal(f.gate.port.events.filter(e=>e.type==='release').length,1)})
