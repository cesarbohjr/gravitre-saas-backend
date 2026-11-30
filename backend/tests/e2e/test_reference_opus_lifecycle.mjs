import {test} from 'node:test'
import assert from 'node:assert/strict'
import {OpusOutputLedger,generationAccounting} from './reference-opus-lifecycle.mjs'
const p=new Uint8Array([1,2])
test('buffered encoder input can produce zero then multiple asynchronous packets',()=>{const x=new OpusOutputLedger(1,3);x.submit(0);x.submit(1);assert.equal(x.take(0),null);x.output(-6500,20000,p);x.output(13500,20000,p);assert.equal(x.take(0).generation,1);assert.equal(x.take(1).seq,1);x.submit(2);x.output(33500,20000,p);assert.equal(x.finish(),true);assert.equal(x.take(2).seq,2)})
test('timestamp misalignment duplicate and unsubmitted output fail closed',()=>{const x=new OpusOutputLedger(1,3);x.submit(0);x.output(0,20000,p);assert.throws(()=>x.output(0,20000,p));assert.throws(()=>x.output(1,20000,p));assert.throws(()=>x.output(20000,20000,p))})
test('retirement during encode suppresses delayed output and new generation is isolated',()=>{const a=new OpusOutputLedger(1,2);a.submit(0);a.retire();assert.equal(a.output(0,20000,p),false);assert.equal(a.take(0),null);const b=new OpusOutputLedger(2,1);b.submit(0);b.output(0,20000,p);assert.equal(b.take(0).generation,2)})
test('bounded encoder window and incomplete flush',()=>{const a=new OpusOutputLedger(1,3,{limit:2});a.submit(0);a.submit(1);assert.throws(()=>a.submit(2));assert.throws(()=>a.finish())})
test('explicit trailing codec padding is not authorized as speech',()=>{const a=new OpusOutputLedger(1,1);a.submit(0);a.output(-6500,20000,p);assert.equal(a.output(13500,20000,p),false);assert.equal(a.padding,1);assert.equal(a.finish(),true)})
test('generation accounting separates cancelled original and replacement loss including tail',()=>{const a=generationAccounting([{g:1,seq:0,accepted:true},{g:2,seq:0,accepted:true},{g:2,seq:0,accepted:true}],[{g:2,seq:0}],[{g:1,seq:1}],{1:2,2:2});assert.equal(a[1].expired,1);assert.equal(a[2].expired,0);assert.equal(a[2].unreceived,1);assert.equal(a[2].unrendered,1)})
