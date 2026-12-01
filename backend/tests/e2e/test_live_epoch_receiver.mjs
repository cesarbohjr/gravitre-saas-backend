import assert from 'node:assert/strict';
import {sampleTimestamp,decoderSlot,LiveReceiver} from './live-epoch-receiver.mjs';
assert.equal(sampleTimestamp(12480),260000);assert.throws(()=>sampleTimestamp(1));assert.throws(()=>sampleTimestamp(-960));
const messages=[],decoders=[];let now=0;
const r=new LiveReceiver({session:'s',port:{postMessage:m=>messages.push(m)},now:()=>now,makeDecoder:out=>{const d={out,reset(){this.resetCalled=true},close(){this.closed=true},decodeQueueSize:0};decoders.push(d);return d}});
const proof=(g,i=0)=>({ssrc:1,timestamp:i*960,digest:'a'.repeat(64),sequence:i,generation:g,provenance:{generation:g,epoch:g,index:i,source_pts:i*960,encoder_pts:i*960,digest:'a'.repeat(64)}});
r.begin(1);assert.equal(r.proof(proof(2),'s'),false);assert.equal(r.proof(proof(1),'foreign'),false);assert.equal(r.proof(proof(1),'s'),true);assert.equal(r.proof(proof(1),'s'),false);r.cut();assert(decoders[0].closed);assert.equal(r.proof(proof(1),'s'),false);r.begin(2);let closed=false;decoders[0].out({close(){closed=true}});assert(closed);assert.equal(messages.filter(m=>m.type==='pcm').length,0);
for(let i=0;i<100;i++)r.proof(proof(2,i),'s');assert(r.size()<=32);now=181;r.tick();assert.equal(r.size(),0);
console.log('timestamp, authority, retirement, capacity and expiry checks passed');

const slots=new Map([[260000,{}],[280000,{}]]);assert.equal(decoderSlot(slots,259999),260000);assert.equal(decoderSlot(slots,260000),260000);assert.equal(decoderSlot(slots,259998),null);assert.equal(decoderSlot(new Map([[259999,{}],[260000,{}]]),259999),null);
const pair=new LiveReceiver({session:'s',port:{postMessage(){}},limit:1,makeDecoder:()=>({decodeQueueSize:0}),now:()=>0});pair.begin(1);const p=proof(1);assert(pair.proof(p,'s'));assert(pair.media({...p,payload:[1]},'s'));assert.equal(pair.ready.size,1);assert.equal(pair.size(),1);

// Missing source index must not create a decoder clock hole. A reset waits for pending output.
globalThis.EncodedAudioChunk=class{constructor(v){Object.assign(this,v)}};
for(const clockMode of ['continuous','reset']){
 let time=0;const ds=[],msgs=[];
 const x=new LiveReceiver({session:'s',clockMode,now:()=>time,port:{postMessage:m=>msgs.push(m)},makeDecoder:out=>{const d={out,inputs:[],decodeQueueSize:0,decode(v){this.inputs.push(v)},reset(){},close(){this.closed=true}};ds.push(d);return d}});
 const put=i=>{const p=proof(1,i);assert(x.proof(p,'s'));assert(x.media({...p,payload:[1]},'s'))};
 const output=(d,ts)=>d.out({timestamp:ts,numberOfFrames:960,sampleRate:48000,copyTo(a){a.fill(.1)},close(){}});
 x.begin(1);put(0);x.tick();assert.equal(ds[0].inputs[0].timestamp,0);
 put(2);time=180;x.tick();
 if(clockMode==='reset'){assert.equal(ds.length,1);assert.equal(ds[0].inputs.length,1)}
 output(ds[0],0);x.tick();
 const last=ds.at(-1);assert.equal(last.inputs.at(-1).timestamp,clockMode==='reset'?0:20000);
 output(last,last.inputs.at(-1).timestamp);assert.equal(x.errors.length,0);
 const pcm=x.trace.filter(e=>e.type==='pcm');assert.deepEqual(pcm.map(e=>e.sourceUs),[0,40000]);assert.deepEqual(pcm.map(e=>e.index),[0,2]);
 if(clockMode==='reset'){assert(ds[0].closed);output(ds[0],0);assert.equal(x.trace.filter(e=>e.type==='pcm').length,2)}
 x.cut();output(last,0);assert.equal(x.trace.filter(e=>e.type==='pcm').length,2);
}
console.log('missing-packet clock separation and discontinuity retirement passed');

for(const recovery of ['deadline','conceal']){
 let t=0;const messages=[],decoders=[];
 const x=new LiveReceiver({session:'s',recovery,now:()=>t,port:{postMessage:m=>messages.push(m)},makeDecoder:out=>{const d={out,inputs:[],decodeQueueSize:0,decode(v){this.inputs.push(v)},reset(){},close(){}};decoders.push(d);return d}});
 const put=i=>{const p=proof(1,i);assert(x.proof(p,'s'));assert(x.media({...p,payload:[1]},'s'))};
 x.begin(1);put(0);x.tick();decoders[0].out({timestamp:0,numberOfFrames:960,sampleRate:48000,copyTo(a){a.fill(.1)},close(){}});
 put(2);t=21;x.tick();assert.equal(x.next,3);assert.equal(x.trace.filter(e=>e.type==='gap').length,1);
 assert.equal(x.trace.filter(e=>e.type==='conceal').length,recovery==='conceal'?1:0);
 assert.equal(decoders[0].inputs[1].timestamp,20000);x.cut();assert.equal(x.trace.filter(e=>e.type==='decode-cancelled').length,1);assert.equal(x.lastPCM,null);
}
console.log('bounded recovery, synthetic concealment and explicit cancellation accounting passed');

// Reliable unordered proofs are independent; a later index can reconcile first,
// but only the active generation, exact packet identity and source order decode.
{
 const inputs=[];const x=new LiveReceiver({session:'s',now:()=>0,port:{postMessage(){}},makeDecoder:()=>({decodeQueueSize:0,decode(v){inputs.push(v)},reset(){},close(){}})});
 x.begin(1);const p0=proof(1,0),p1=proof(1,1),p2=proof(1,2);
 assert(x.media({...p0,payload:[1]},'s'));assert(x.media({...p1,payload:[1]},'s'));assert(x.media({...p2,payload:[1]},'s'));
 assert(x.proof(p2,'s'));assert(x.proof(p1,'s'));x.tick();assert.equal(inputs.length,0);
 assert.equal(x.proof(proof(2,0),'s'),false);assert(x.proof(p0,'s'));x.tick();
 assert.deepEqual(x.trace.filter(e=>e.type==='decode').map(e=>e.index),[0,1,2]);
 assert.deepEqual(inputs.map(v=>v.timestamp),[0,20000,40000]);assert.equal(x.proof(p1,'s'),false);
 assert.equal(x.errors.length,0);x.cut();assert.equal(x.proof(p2,'s'),false);
}
console.log('unordered proof delivery preserves exact authority and decode order');

// One-sided arrivals get a bounded grace; completely absent slots do not.
for(const side of ['proof','media','none'])for(const arrives of [true,false]){
 let t=0;const inputs=[];const x=new LiveReceiver({session:'s',recovery:'deadline',now:()=>t,port:{postMessage(){}},makeDecoder:()=>({decodeQueueSize:0,decode(v){inputs.push(v)},reset(){},close(){}})});
 x.begin(1);const p0=proof(1,0),p1=proof(1,1);
 if(side==='proof')assert(x.proof(p0,'s'));if(side==='media')assert(x.media({...p0,payload:[1]},'s'));
 assert(x.proof(p1,'s'));assert(x.media({...p1,payload:[1]},'s'));x.tick();t=21;x.tick();
 if(side==='none'){assert.equal(x.next,2);continue;}
 assert.equal(x.next,0);
 if(arrives){t=50;if(side==='proof')assert(x.media({...p0,payload:[1]},'s'));else assert(x.proof(p0,'s'));x.tick();assert.deepEqual(x.trace.filter(e=>e.type==='decode').map(e=>e.index),[0,1]);}
 else{t=61;x.tick();assert.equal(x.next,2);assert.equal(x.trace.find(e=>e.type==='gap').graceMs,40);assert.equal(x.proof(p0,'s'),false);}
 assert.equal(x.errors.length,0);x.cut();
}
console.log('bounded one-sided reconciliation grace passed');

// Early replacement transport data is staged, never admitted before BEGIN.
{
 let t=0;const inputs=[],messages=[];
 const x=new LiveReceiver({session:'s',recovery:'deadline',now:()=>t,port:{postMessage:m=>messages.push(m)},makeDecoder:()=>({decodeQueueSize:0,decode(v){inputs.push(v)},reset(){},close(){}})});
 x.begin(1);x.cut();x.armHandoff(2);const p=proof(2,0),old=proof(1,1);
 assert.equal(x.proof(p,'s'),false);assert.equal(x.stageProof(p,'foreign'),false);
 assert.equal(x.stageProof(proof(3,0),'s'),false);
 assert(x.stageMedia({...old,payload:[1]},'s'));assert.equal(x.stageProof(old,'s'),false);
 assert(x.stageMedia({...p,payload:[1]},'s'));t=20;assert(x.stageProof(p,'s'));x.tick();
 assert.equal(x.active,0);assert.equal(inputs.length,0);assert.equal(messages.filter(m=>m.type==='pcm').length,0);
 assert.throws(()=>x.begin(3));x.begin(2);x.tick();assert.equal(inputs.length,1);
 assert.equal(x.trace.find(e=>e.type==='matched').mediaAt,0);assert.equal(x.trace.find(e=>e.type==='matched').proofAt,20);
 x.cut();x.armHandoff(3);assert(x.stageProof(proof(3,0),'s'));t=201;x.tick();assert.equal(x.size(),0);x.abortHandoff();assert.equal(x.handoff,0);
}
{
 const x=new LiveReceiver({session:'s',limit:2,now:()=>0,port:{postMessage(){}},makeDecoder:()=>({decodeQueueSize:0,reset(){},close(){}})});
 x.begin(1);x.cut();x.armHandoff(2);assert(x.stageProof(proof(2,0),'s'));assert(x.stageProof(proof(2,1),'s'));assert.equal(x.stageProof(proof(2,2),'s'),false);assert.equal(x.size(),2);x.abortHandoff();assert.equal(x.size(),0);
}
console.log('bounded inactive generation handoff and abort passed');
