import test from 'node:test'
import assert from 'node:assert/strict'
import { bindReplacementRoute, applyNativeReceiverTarget } from './native-split-reply-route.mjs'
test('a single server-confirmed epoch switches aligned gains, never by audio guess',()=>{
  const calls=[]
  const mk=k=>({setValueAtTime:(v,t)=>calls.push([k,v,t])})
  const cut=bindReplacementRoute({mid:'3',oldGain:mk('old'),nextGain:mk('new'),context:{currentTime:1.25}})
  const request={type:'qa-reply-switch',generation:2,mid:'3'}
  assert.equal(cut({...request,mid:'0'}),null)
  assert.equal(cut({...request,generation:1}),null)
  assert.equal(cut({...request,generation:3}),null)
  assert.equal(cut(null),null)
  assert.deepEqual(calls,[])
  assert.equal(cut(request),1.25)
  assert.equal(cut(request),null)
  assert.deepEqual(calls,[['old',0,1.25],['new',1,1.25]])
})
test('refuses empty track identity and aliased audio gains',()=>{
  assert.throws(()=>bindReplacementRoute({mid:'',oldGain:{},nextGain:{}}))
  const gain={}
  assert.throws(()=>bindReplacementRoute({mid:'3',oldGain:gain,nextGain:gain}))
})

test('applies and verifies the same zero hint on both independent receivers',()=>{
  const old={jitterBufferTarget:null}, next={jitterBufferTarget:null}
  assert.equal(applyNativeReceiverTarget(old,0),0)
  assert.equal(applyNativeReceiverTarget(next,0),0)
  assert.deepEqual([old.jitterBufferTarget,next.jitterBufferTarget],[0,0])
})
test('does not pretend an unsupported or ignored hint was applied',()=>{
  assert.throws(()=>applyNativeReceiverTarget({},0))
  const fixed={set jitterBufferTarget(_v){},get jitterBufferTarget(){return null}}
  assert.throws(()=>applyNativeReceiverTarget(fixed,0))
  assert.equal(applyNativeReceiverTarget(fixed,null),null)
})
