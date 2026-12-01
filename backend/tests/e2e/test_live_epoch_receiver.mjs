import assert from 'node:assert/strict';
import {sampleTimestamp,LiveReceiver} from './live-epoch-receiver.mjs';
assert.equal(sampleTimestamp(12480),260000);assert.throws(()=>sampleTimestamp(1));assert.throws(()=>sampleTimestamp(-960));
const messages=[],decoders=[];let now=0;
const r=new LiveReceiver({session:'s',port:{postMessage:m=>messages.push(m)},now:()=>now,makeDecoder:out=>{const d={out,reset(){this.resetCalled=true},close(){this.closed=true},decodeQueueSize:0};decoders.push(d);return d}});
const proof=(g,i=0)=>({ssrc:1,timestamp:i*960,digest:'a'.repeat(64),sequence:i,generation:g,provenance:{generation:g,epoch:g,index:i,source_pts:i*960,encoder_pts:i*960,digest:'a'.repeat(64)}});
r.begin(1);assert.equal(r.proof(proof(2),'s'),false);assert.equal(r.proof(proof(1),'foreign'),false);assert.equal(r.proof(proof(1),'s'),true);assert.equal(r.proof(proof(1),'s'),false);r.cut();assert(decoders[0].closed);assert.equal(r.proof(proof(1),'s'),false);r.begin(2);let closed=false;decoders[0].out({close(){closed=true}});assert(closed);assert.equal(messages.filter(m=>m.type==='pcm').length,0);
for(let i=0;i<100;i++)r.proof(proof(2,i),'s');assert(r.size()<=32);now=181;r.tick();assert.equal(r.size(),0);
console.log('timestamp, authority, retirement, capacity and expiry checks passed');
