import {test} from 'node:test'
import assert from 'node:assert/strict'
import {profiles,netemArgs} from './reference-network-matrix.mjs'
test('matrix includes every requested IP impairment and finite bandwidth constraints',()=>{assert.equal(profiles.length,14);assert.equal(new Set(profiles.map(p=>p.id)).size,14);for(const p of profiles)assert.ok(netemArgs(p).includes('1000'));assert.deepEqual(profiles.filter(p=>p.id.startsWith('delay-')).map(p=>p.delay),[50,100,200]);assert.deepEqual(profiles.filter(p=>p.id.startsWith('jitter-')).map(p=>p.jitter),[10,30,50]);assert.deepEqual(profiles.filter(p=>p.id.startsWith('loss-')).map(p=>p.loss),[1,3,5])})
test('unregistered impairment rejected',()=>assert.throws(()=>netemArgs({id:'clean',delay:999,jitter:0,loss:0,rate:0})))
