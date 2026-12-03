import assert from "node:assert/strict"
import { spawnSync } from "node:child_process"
import { test } from "node:test"
import { attributeRenderedVoice } from "./attribute_rendered_voice.mjs"

// Codec-only reproducible check. This does not exercise RTP, browser jitter,
// packet loss concealment, capture alignment, provider speech, or live QA.
function ffmpeg(args, input) {
  const result = spawnSync("ffmpeg", ["-hide_banner", "-loglevel", "error", ...args], { input })
  assert.ifError(result.error)
  assert.equal(result.status, 0, result.stderr.toString())
  return result.stdout
}
function source(frequency, frames) {
  const result = Buffer.alloc(frames * 2)
  for (let i = 0; i < frames; i++) {
    const time = i / 24000
    const gain = Math.min(1, i/240, (frames-1-i)/240)
    result.writeInt16LE(Math.round(6000 * gain * Math.sin(2*Math.PI*(frequency*time+20*time*time))), i*2)
  }
  return result
}
function opus(input) {
  const encoded = ffmpeg(["-f","s16le","-ar","24000","-ac","1","-i","pipe:0",
    "-c:a","libopus","-application","voip","-b:a","64k","-f","opus","pipe:1"], input)
  return ffmpeg(["-f","ogg","-i","pipe:0","-f","s16le","-ac","1","-ar","48000","pipe:1"], encoded)
}
function fixture(old, next, rendered) {
  const id = "2".repeat(32)
  return [{
    captureId:id,path:"native",clockId:"decoder-test",sampleRate:48000,triggerFrames:[7680],cancelledReplyId:17,
    windows:[{startFrame:0,pcm16:rendered.toString("base64")}],
  },{
    captureId:id,path:"native",complete:true,sampleRate:24000,frames:(old.length+next.length)/2,
    chunks:[{sourceStartFrame:0,replyId:17,pcm16:old.toString("base64")},
      {sourceStartFrame:old.length/2,replyId:18,pcm16:next.toString("base64")}],
  }]
}
test("Opus-decoded distinct replies retain identity", () => {
  const old=source(430,7680),next=source(1120,11520)
  const rendered=opus(Buffer.concat([old,Buffer.alloc(7680*2),next,Buffer.alloc(7680*2)]))
  const result=attributeRenderedVoice(...fixture(old,next,rendered))
  assert.equal(result.oldAfterNew,false)
  assert.ok(Math.abs(result.interruptResidualMs-160)<=result.windowMs)
})
test("Opus-decoded identical replies do not create attribution evidence", () => {
  const old=source(430,7680)
  const rendered=opus(Buffer.concat([old,Buffer.alloc(7680*2),old,Buffer.alloc(7680*2)]))
  assert.throws(()=>attributeRenderedVoice(...fixture(old,old,rendered)), /ambiguous audible reply/)
})
