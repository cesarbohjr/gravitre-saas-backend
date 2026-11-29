import {test} from 'node:test'
import assert from 'node:assert/strict'
import {Receiver,encode,decode,boundedSend,playbackSlot,generationSlot,HEADER} from './reference-media-identity.mjs'
const begin=(generation,session='a')=>({type:'begin',session,generation})
const pcm=(generation,seq=0,session='a',value=.25)=>({type:'pcm',session,generation,seq,samples:new Float32Array(960).fill(value)})
test('unknown and foreign media fail closed',()=>{const r=new Receiver('a');assert.equal(r.accept(pcm(1)),false);assert.equal(r.accept(begin(1,'b')),false);assert.equal(r.accept(begin(1)),true);assert.equal(r.accept(pcm(1,0,'b')),false)})
test('cut clears queued data and rejects delayed original media',()=>{const r=new Receiver('a');r.accept(begin(1));r.accept(pcm(1));r.cut();r.cut();assert.equal(r.pull(),null);assert.equal(r.accept(pcm(1,1)),false);assert.equal(r.accept(begin(1)),false);assert.equal(r.accept(begin(2)),true);assert.equal(r.accept(pcm(1,2)),false);assert.equal(r.accept(pcm(2)),true);assert.deepEqual(r.pull(),pcm(2).samples)})
test('strict ordering and duplicate rejection',()=>{const r=new Receiver('a');assert.equal(r.accept(begin(2)),false);r.accept(begin(1));assert.equal(r.accept(pcm(1,1)),false);assert.equal(r.accept(pcm(1)),true);assert.equal(r.accept(pcm(1)),false);assert.equal(r.accept(pcm(1,1)),true)})
test('repeated interruptions and reconnect',()=>{const r=new Receiver('a');r.accept(begin(1));r.cut();r.accept(begin(2));r.cut();assert.equal(r.accept(pcm(2)),false);r.close();assert.equal(r.accept(begin(3)),false);const n=new Receiver('b');assert.equal(n.accept(begin(1)),false);assert.equal(n.accept(begin(1,'b')),true)})
test('bounded queue retires overflowing generation',()=>{const r=new Receiver('a',1);r.accept(begin(1));r.accept(pcm(1));assert.equal(r.accept(pcm(1,1)),false);assert.equal(r.pull(),null);assert.equal(r.accept(pcm(1,1)),false)})
test('malformed payload never authorizes samples',()=>{const r=new Receiver('a');r.accept(begin(1));for(const samples of [null,new Float32Array(959),new Float32Array(960).fill(NaN)])assert.equal(r.accept({...pcm(1),samples}),false);assert.equal(r.accept(pcm(1)),true)})

const sid='0123456789abcdef0123456789abcdef'
test('binary envelope preserves exact PCM16 and identity',()=>{const m=pcm(3,7,sid,-.25);const bytes=encode(m);assert.equal(bytes.byteLength,HEADER+1920);assert.deepEqual(decode(bytes),m);assert.deepEqual(decode(encode(begin(3,sid))),begin(3,sid))})
test('invalid version length format and session are rejected',()=>{const bytes=encode(pcm(1,0,sid));assert.equal(decode(bytes.slice(0,-1)),null);for(const [offset,value] of [[43,2],[42,9],[40,0],[0,0]]){const bad=bytes.slice(0);new DataView(bad).setUint8(offset,value);assert.equal(decode(bad),null)}assert.throws(()=>encode(pcm(1,0,'a')))})
test('binary stale frames still fail closed',()=>{const r=new Receiver(sid);r.accept(decode(encode(begin(1,sid))));r.cut();assert.equal(r.accept(decode(encode(pcm(1,0,sid)))),false);assert.equal(r.accept(decode(encode(begin(2,sid)))),true);assert.equal(r.accept(decode(encode(pcm(2,0,sid)))),true)})
test('backpressure cancellation prevents send after waiting',async()=>{let active=true,sent=0;const c={readyState:'open',bufferedAmount:8192,send(){sent++}};assert.equal(await boundedSend(c,new ArrayBuffer(1964),()=>active,{wait:async()=>{active=false;c.bufferedAmount=0}}),false);assert.equal(sent,0)})
test('backpressure drains within cap or times out without send',async()=>{let time=0,sent=0;const c={readyState:'open',bufferedAmount:8192,send(){sent++}};assert.equal(await boundedSend(c,new ArrayBuffer(1964),()=>true,{now:()=>time,timeoutMs:5,wait:async()=>{time+=2}}),false);assert.equal(sent,0);assert.equal(await boundedSend(c,new ArrayBuffer(1964),()=>true,{wait:async()=>{c.bufferedAmount=0}}),true);assert.equal(sent,1)})
test('playback horizon never schedules beyond cap',()=>{assert.equal(playbackSlot(1,1.2),null);assert.equal(playbackSlot(1,1.1),1.1)})

test('replacement starts with bounded jitter headroom and preserves contiguous scheduling',()=>{const first=generationSlot(1,1,true);assert.equal(first,1.045);assert.equal(generationSlot(1.025,first+.02),first+.02);assert.equal(generationSlot(1.045,first+.04),first+.04)})
test('replacement pre-roll never expands the scheduling cap',()=>{assert.equal(generationSlot(1,1.17,true),null)})
