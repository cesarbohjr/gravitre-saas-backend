import {test} from 'node:test'
import assert from 'node:assert/strict'
import {Receiver} from './reference-media-identity.mjs'
const begin=(generation,session='a')=>({type:'begin',session,generation})
const pcm=(generation,seq=0,session='a',value=.25)=>({type:'pcm',session,generation,seq,samples:new Float32Array(960).fill(value)})
test('unknown and foreign media fail closed',()=>{const r=new Receiver('a');assert.equal(r.accept(pcm(1)),false);assert.equal(r.accept(begin(1,'b')),false);assert.equal(r.accept(begin(1)),true);assert.equal(r.accept(pcm(1,0,'b')),false)})
test('cut clears queued data and rejects delayed original media',()=>{const r=new Receiver('a');r.accept(begin(1));r.accept(pcm(1));r.cut();r.cut();assert.equal(r.pull(),null);assert.equal(r.accept(pcm(1,1)),false);assert.equal(r.accept(begin(1)),false);assert.equal(r.accept(begin(2)),true);assert.equal(r.accept(pcm(1,2)),false);assert.equal(r.accept(pcm(2)),true);assert.deepEqual(r.pull(),pcm(2).samples)})
test('strict ordering and duplicate rejection',()=>{const r=new Receiver('a');assert.equal(r.accept(begin(2)),false);r.accept(begin(1));assert.equal(r.accept(pcm(1,1)),false);assert.equal(r.accept(pcm(1)),true);assert.equal(r.accept(pcm(1)),false);assert.equal(r.accept(pcm(1,1)),true)})
test('repeated interruptions and reconnect',()=>{const r=new Receiver('a');r.accept(begin(1));r.cut();r.accept(begin(2));r.cut();assert.equal(r.accept(pcm(2)),false);r.close();assert.equal(r.accept(begin(3)),false);const n=new Receiver('b');assert.equal(n.accept(begin(1)),false);assert.equal(n.accept(begin(1,'b')),true)})
test('bounded queue retires overflowing generation',()=>{const r=new Receiver('a',1);r.accept(begin(1));r.accept(pcm(1));assert.equal(r.accept(pcm(1,1)),false);assert.equal(r.pull(),null);assert.equal(r.accept(pcm(1,1)),false)})
test('malformed payload never authorizes samples',()=>{const r=new Receiver('a');r.accept(begin(1));for(const samples of [null,new Float32Array(959),new Float32Array(960).fill(NaN)])assert.equal(r.accept({...pcm(1),samples}),false);assert.equal(r.accept(pcm(1)),true)})
