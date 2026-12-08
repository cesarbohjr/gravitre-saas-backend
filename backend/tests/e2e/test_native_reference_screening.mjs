import assert from "node:assert/strict"
import {test} from "node:test"
import {screenNativeReference} from "./native_reference_screening.mjs"

const clean = () => ({
  localSamples:[{rms:.02}], stats:[{type:"outbound-rtp",packetsSent:1}],
  inbound:[{packetsReceived:1}],
  server:["server_input","server_output","producer_cancelled","interrupt_forwarded"].map(boundary=>({boundary})),
  clockSync:{rttMs:1}, interruptPerfMs:100, firstAudioMs:200, secondAudioMs:200,
  interruptResidualMs:300, secondToneSpanMs:1500, secondGapMs:100, oldToneAfterSecond:false,
})

test("unchanged boundaries pass synthetic screening only", ()=>{
  assert.deepEqual(screenNativeReference(clean()), {passed:true,firstMissingWitness:null,
    failures:[],evidenceScope:"synthetic_browser_transport_screening",promotionEligible:false})
})

for (const [field, stage] of [
  ["localSamples","local_input"],["stats","outbound_rtp"],["inbound","inbound_rtp"],
  ["firstAudioMs","rendered_onset"],
]) {
  test("marks absent "+stage+" independently of downstream data", ()=>{
    const result=screenNativeReference({...clean(),[field]:null})
    assert.equal(result.firstMissingWitness,stage)
    assert.equal(result.passed,false)
  })
}

for (const [field, code] of [
  ["interruptResidualMs","interrupt_residual_unmeasured"],
  ["secondToneSpanMs","second_tone_span_unmeasured"],
  ["secondGapMs","second_tone_gap_unmeasured"],
  ["oldToneAfterSecond","reply_attribution_unproven"],
]) {
  test("missing, null or nonfinite "+field+" fails closed", ()=>{
    for (const value of [undefined,null,NaN,Infinity,"0"]) {
      const result=screenNativeReference({...clean(),[field]:value})
      assert.equal(result.passed,false)
      assert.ok(result.failures.includes(code))
    }
  })
}

test("stale reply and over-threshold timing remain hard failures", ()=>{
  assert.deepEqual(screenNativeReference({...clean(),oldToneAfterSecond:true,
    interruptResidualMs:301,secondToneSpanMs:1499,secondGapMs:101}).failures,
  ["cross_reply_audio","interrupt_residual_over_screening_bound","incomplete_second_tone","second_tone_gap_over_screening_bound"])
})

test("failure to witness server output is distinct from missing inbound or render", ()=>{
  const trial=clean()
  trial.server=trial.server.filter(({boundary})=>boundary!=="server_output")
  assert.equal(screenNativeReference(trial).firstMissingWitness,"server_output")
})

test("missing cancel trace fails even when replacement timing is measured", ()=>{
  const trial=clean()
  trial.server=trial.server.filter(({boundary})=>boundary!=="producer_cancelled")
  assert.deepEqual(screenNativeReference(trial).failures,["missing_cancellation_trace"])
})
