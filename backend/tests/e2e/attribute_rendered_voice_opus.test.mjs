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
function opus(input, rate = 48000) {
  const encoded = ffmpeg(["-f","s16le","-ar","24000","-ac","1","-i","pipe:0",
    "-c:a","libopus","-application","voip","-b:a","64k","-f","opus","pipe:1"], input)
  return ffmpeg(["-f","ogg","-i","pipe:0","-f","s16le","-ac","1","-ar",String(rate),"pipe:1"], encoded)
}
function fixture(old, next, rendered, sampleRate = 48000) {
  const id = "2".repeat(32)
  return [{
    captureId:id,path:"native",clockId:"decoder-test",sampleRate,triggerFrames:[sampleRate * .16],cancelledReplyId:17,
    windows:[{startFrame:0,pcm16:rendered.toString("base64")}],
  },{
    captureId:id,path:"native",complete:true,sampleRate:24000,frames:(old.length+next.length)/2,
    chunks:[{sourceStartFrame:0,replyId:17,pcm16:old.toString("base64")},
      {sourceStartFrame:old.length/2,replyId:18,pcm16:next.toString("base64")}],
  }]
}
for (const rate of [24000, 44100, 48000]) {
  test(`Opus-decoded distinct replies retain identity at ${rate} Hz`, () => {
    const old=source(430,7680),next=source(1120,11520)
    const rendered=opus(Buffer.concat([old,Buffer.alloc(7680*2),next,Buffer.alloc(7680*2)]), rate)
    const result=attributeRenderedVoice(...fixture(old,next,rendered,rate))
    assert.equal(result.sampleRate,rate)
    assert.equal(result.oldAfterNew,false)
    assert.ok(Math.abs(result.interruptResidualMs-160)<=result.windowMs)
    assert.equal(result.windows.at(-1).endFrameExclusive, rendered.length/2)
    if (rate===44100) {
      assert.deepEqual(new Set(result.windows.slice(0,5).map(w=>w.endFrameExclusive-w.startFrame)),new Set([705,706]))
    }
  })
}
test("Opus-decoded identical replies do not create attribution evidence", () => {
  const old=source(430,7680)
  const rendered=opus(Buffer.concat([old,Buffer.alloc(7680*2),old,Buffer.alloc(7680*2)]))
  assert.throws(()=>attributeRenderedVoice(...fixture(old,old,rendered)), /ambiguous audible reply/)
})

test("isolated duplicate clock stamps use a conservative allowance, never conceal missing quanta", () => {
  const old=source(430,7680), next=source(1120,11520)
  const rendered=opus(Buffer.concat([old,Buffer.alloc(7680*2),next,Buffer.alloc(7680*2)]))
  const [witness,reference]=fixture(old,next,rendered)
  const strict=attributeRenderedVoice(witness,reference)
  witness.windows=[]
  for(let i=0;i<rendered.length/2;i+=128)
    witness.windows.push({startFrame:i,observedFrame:i,pcm16:rendered.subarray(i*2,(i+128)*2).toString("base64")})
  witness.windows[21].observedFrame=witness.windows[20].observedFrame
  const corrected=attributeRenderedVoice(witness,reference)
  assert.equal(corrected.clockAllowanceMs,128*1000/48000)
  assert.equal(corrected.interruptResidualMs,strict.interruptResidualMs+corrected.clockAllowanceMs)
  const withoutBlock={...witness,windows:witness.windows.filter((_,i)=>i!==43)}
  assert.throws(()=>attributeRenderedVoice(withoutBlock,reference),/browser render gap/)
  witness.windows[22].observedFrame=witness.windows[21].observedFrame
  assert.throws(()=>attributeRenderedVoice(witness,reference),/unreconciled browser clock stamp/)
})

test("fixture-only slice matching recovers an unaligned fading PCM boundary", () => {
  const tone=hz=>{
    const b=Buffer.alloc(48000)
    for(let i=0;i<24000;i++)b.writeInt16LE(Math.trunc(6000*Math.sin(2*Math.PI*hz*i/24000)*Math.min(1,i/2000,(23999-i)/2000)),i*2)
    return b
  }
  const old=tone(330), next=tone(770)
  const rendered=ffmpeg(["-f","s16le","-ar","24000","-ac","1","-i","pipe:0","-f","s16le","-ar","44100","pipe:1"],
    Buffer.concat([Buffer.alloc(3840*2),old.subarray(0,7200*2),Buffer.alloc(3000*2),next,Buffer.alloc(5000*2)]))
  const [witness,reference]=fixture(old,next,rendered,44100)
  witness.triggerFrames=[Math.round((3840+6000)*44100/24000)]
  assert.throws(()=>attributeRenderedVoice(witness,reference),/ambiguous audible reply/)
  const result=attributeRenderedVoice(witness,reference,{fixtureEdgeSplits:true})
  assert.equal(result.oldAfterNew,false)
  assert.ok(result.interruptResidualMs>=50 && result.interruptResidualMs<=66)
  const identical={...reference,chunks:[reference.chunks[0],{...reference.chunks[1],pcm16:old.toString("base64")}]}
  assert.throws(()=>attributeRenderedVoice(witness,identical,{fixtureEdgeSplits:true}),/ambiguous audible reply/)
})

test("fixture gain normalization identifies a cut fade but rejects an internal raw gap and mixed replies", () => {
  const tone=(hz, frames=24000)=> {
    const samples=Buffer.alloc(frames*2)
    for(let i=0;i<frames;i++)samples.writeInt16LE(Math.trunc(4500*Math.sin(2*Math.PI*hz*i/24000)),i*2)
    return samples
  }
  const old=tone(330), next=tone(770)
  const oldHeard=Buffer.from(old.subarray(0,7680*2))
  // Deliberately start the abrupt PCM cut fade inside a measurement window.
  for(let i=7344;i<7680;i++)oldHeard.writeInt16LE(Math.trunc(oldHeard.readInt16LE(i*2)*(7680-i)/336),i*2)
  const evidence=(played)=>{
    const rendered=ffmpeg(["-f","s16le","-ar","24000","-ac","1","-i","pipe:0","-f","s16le","-ar","44100","pipe:1"],
      Buffer.concat([played,Buffer.alloc(7600*2),next,Buffer.alloc(4600*2)]))
    return fixture(old,next,rendered,44100)
  }
  const options={fixtureEdgeSplits:true}
  assert.equal(attributeRenderedVoice(...evidence(oldHeard),options).oldAfterNew,false)
  const gapped=Buffer.from(oldHeard)
  // Less than one original 16 ms window, well inside one reply.
  gapped.fill(0,4000*2,4168*2)
  assert.throws(()=>attributeRenderedVoice(...evidence(gapped),options),/audible continuity gap/)
  const mixed=Buffer.from(oldHeard)
  for(let i=3600;i<4300;i++)
    mixed.writeInt16LE(Math.trunc((old.readInt16LE(i*2)+next.readInt16LE(i*2))/2),i*2)
  assert.throws(()=>attributeRenderedVoice(...evidence(mixed),options),/ambiguous audible reply/)
})

test("a short PCM fade tail must match the waveform phase, not simply inherit the previous label", () => {
  const tone=hz=>{
    const b=Buffer.alloc(48000)
    for(let i=0;i<24000;i++)b.writeInt16LE(Math.round(4500*Math.sin(2*Math.PI*hz*i/24000)),i*2)
    return b
  }
  const old=tone(330), next=tone(770), boundary=7680, end=boundary+60
  const fade=Buffer.from(old.subarray(0,end*2))
  for(let i=boundary-200;i<end;i++)fade.writeInt16LE(Math.round(fade.readInt16LE(i*2)*(end-i)/260),i*2)
  const evidence=played=>fixture(old,next,
    Buffer.concat([played,Buffer.alloc((7680-60)*2),next,Buffer.alloc(7680*2)]),24000)
  const options={fixtureEdgeSplits:true}
  const result=attributeRenderedVoice(...evidence(fade),options)
  assert.equal(result.windows.find(w=>w.startFrame===boundary).identity,"old")
  const wrongTail=Buffer.from(fade)
  next.copy(wrongTail,boundary*2,boundary*2,end*2)
  assert.throws(()=>attributeRenderedVoice(...evidence(wrongTail),options),/ambiguous audible reply/)
})
