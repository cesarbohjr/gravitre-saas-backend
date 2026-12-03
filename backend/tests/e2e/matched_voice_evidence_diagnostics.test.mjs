import assert from "node:assert/strict"
import { test } from "node:test"
import { attributeRenderedVoice, attributionEvidenceIssues } from "./attribute_rendered_voice.mjs"

function fixture(path="pcm") {
  const captureId="a".repeat(32)
  return [
    {captureId,path,clockId:"redacted-clock",sampleRate:48000,triggerFrames:[4096],
      cancelledReplyId:17,truncated:false,windows:[]},
    {captureId,path,complete:true,sampleRate:24000,chunks:[]},
  ]
}

for (const path of ["pcm","native"]) {
  test(path+" scoped evidence passes metadata screening but is not a latency pass", () => {
    const [witness,reference]=fixture(path)
    assert.deepEqual(attributionEvidenceIssues(witness,reference),[])
    assert.throws(()=>attributeRenderedVoice(witness,reference),/expected two source replies/)
  })
}

const cases=[
  ["capture_id_invalid","witness",{captureId:"private-value"}],
  ["capture_id_mismatch","reference",{captureId:"b".repeat(32)}],
  ["playback_path_invalid","witness",{path:"unrecognized-path"}],
  ["playback_path_mismatch","reference",{path:"native"}],
  ["reference_incomplete","reference",{complete:false}],
  ["witness_truncated","witness",{truncated:true}],
  ["clock_missing","witness",{clockId:""}],
  ["witness_rate_unsupported","witness",{sampleRate:44100}],
  ["reference_rate_unsupported","reference",{sampleRate:16000}],
  ["trigger_count_invalid","witness",{triggerFrames:[]}],
  ["trigger_count_invalid","witness",{triggerFrames:[1,2]}],
  ["trigger_frame_invalid","witness",{triggerFrames:[0.5]}],
  ["cancelled_reply_invalid","witness",{cancelledReplyId:-1}],
]
for(const [i,[reason,side,patch]] of cases.entries()){
  test(reason+" fails closed ("+(i+1)+")",()=>{
    const [witness,reference]=fixture()
    Object.assign(side==="witness"?witness:reference,patch)
    assert.ok(attributionEvidenceIssues(witness,reference).includes(reason))
    assert.throws(()=>attributeRenderedVoice(witness,reference), new RegExp(reason))
  })
}

test("absent input has a fixed label and does not inspect audio",()=>{
  const [witness,reference]=fixture()
  assert.deepEqual(attributionEvidenceIssues(undefined,reference),["witness_missing"])
  assert.deepEqual(attributionEvidenceIssues(witness,undefined),["reference_missing"])
  Object.assign(reference,{captureId:"private-reference",path:"private-path",chunks:["private-pcm"]})
  assert.throws(()=>attributeRenderedVoice(witness,reference),e=>
    e.message==="unpaired or incomplete attribution evidence: capture_id_mismatch,playback_path_mismatch")
})
