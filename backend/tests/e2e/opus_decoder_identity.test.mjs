import {test} from 'node:test'
import assert from 'node:assert/strict'
import {DecoderIdentity} from './opus_decoder_identity.mjs'
test('valid output consumes identity once',()=>{const a=new DecoderIdentity(1);a.submit(0);assert.equal(a.output(1,0,960,20000),true);assert.throws(()=>a.output(1,0,960,20000));a.submit(1);assert.throws(()=>a.output(1,0,960,20000));assert.equal(a.output(1,20000,960,20000),true)})
test('unsubmitted and misaligned output fail closed',()=>{const a=new DecoderIdentity(1);assert.throws(()=>a.output(1,0,960,20000));a.submit(0);for(const t of [-1,1,20000])assert.throws(()=>a.output(1,t,960,20000));assert.throws(()=>a.output(1,0,959,20000));assert.throws(()=>a.output(1,0,960,19999));assert.equal(a.output(1,0,960,20000),true)})
test('retirement and wrong generation cannot consume replacement identity',()=>{const a=new DecoderIdentity(1);a.submit(0);a.retire();assert.equal(a.output(1,0,960,20000),false);const b=new DecoderIdentity(2);b.submit(0);assert.equal(b.output(1,0,960,20000),false);assert.equal(b.output(2,0,960,20000),true)})
test('sequence 13 remains strict pending observed decoder residual',()=>{const a=new DecoderIdentity(2);for(let i=0;i<13;i++){a.submit(i);a.output(2,i*20000,960,20000)}a.submit(13);assert.throws(()=>a.output(2,259999,960,20000));assert.equal(a.output(2,260000,960,20000),true)})
