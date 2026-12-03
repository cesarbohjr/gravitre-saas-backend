import { chromium } from "playwright"
import { createServer } from "node:http"
import { writeFileSync } from "node:fs"
import { attributeRenderedVoice } from "./attribute_rendered_voice.mjs"

const worklet = `
class Witness extends AudioWorkletProcessor {
  process(inputs, outputs) {
    const x = inputs[0]?.[0]
    const pcm = new Int16Array(outputs[0][0].length)
    if (x) for (let i=0;i<pcm.length;i++)
      pcm[i]=Math.round(Math.max(-1,Math.min(1,x[i]))*32767)
    this.port.postMessage({startFrame:currentFrame,pcm},[pcm.buffer])
    return true
  }
}
registerProcessor("webrtc-opus-witness", Witness)
`
const server = createServer((req,res) => {
  if (req.url === "/probe.js") {
    res.setHeader("Content-Type","application/javascript")
    res.end(worklet)
  } else {
    res.setHeader("Content-Type","text/html")
    res.end("<!doctype html><title>Isolated WebRTC Opus attribution fixture</title>")
  }
})
await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve))
const evidence={sourceSha:process.env.GITHUB_SHA,scope:"synthetic Chromium RTP/Opus attribution only",promotionEligible:false,trials:[]}
let browser
try {
  browser=await chromium.launch({args:["--autoplay-policy=no-user-gesture-required"]})
  const page=await browser.newPage()
  await page.goto("http://127.0.0.1:"+server.address().port)
  const frame=await page.evaluate(async()=>{
    const ctx=new AudioContext({sampleRate:48000})
    const a=new RTCPeerConnection({iceServers:[]})
    const b=new RTCPeerConnection({iceServers:[]})
    const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))
    const until=async(condition,reason)=>{
      for(let i=0;i<200;i++){if(condition())return;await wait(25)}
      throw Error(reason)
    }
    let remote, receiverElement
    b.ontrack=e=>{remote=e.track}
    try {
      await ctx.resume()
      if(ctx.sampleRate!==48000)throw Error("unexpected rate")
      await ctx.audioWorklet.addModule("/probe.js")
      const outgoing=ctx.createMediaStreamDestination()
      a.addTrack(outgoing.stream.getAudioTracks()[0])
      await a.setLocalDescription(await a.createOffer())
      await until(()=>a.iceGatheringState==="complete","offer ICE incomplete")
      await b.setRemoteDescription(a.localDescription)
      await b.setLocalDescription(await b.createAnswer())
      await until(()=>b.iceGatheringState==="complete","answer ICE incomplete")
      await a.setRemoteDescription(b.localDescription)
      await until(()=>remote && b.connectionState==="connected","RTP not connected")
      const probe=new AudioWorkletNode(ctx,"webrtc-opus-witness",{channelCount:1,channelCountMode:"explicit",outputChannelCount:[1]})
      const stream=new MediaStream([remote])
      // Keep the incoming media track in Chromium's playback graph. The
      // element is muted, so the worklet remains the only measured path.
      receiverElement=document.createElement("audio")
      receiverElement.muted=true
      receiverElement.playsInline=true
      receiverElement.srcObject=stream
      document.body.append(receiverElement)
      await receiverElement.play()
      const input=ctx.createMediaStreamSource(stream)
      input.connect(probe).connect(ctx.destination)
      const windows=[]
      let audibleBlocks=0
      probe.port.onmessage=({data:{startFrame,pcm}})=>{
        if (pcm.some(x=>Math.abs(x)>500)) audibleBlocks++
        const bytes=new Uint8Array(pcm.buffer)
        windows.push({startFrame,pcm16:btoa(String.fromCharCode(...bytes))})
      }
      const signal=(frequency,frames)=>Int16Array.from({length:frames},(_,i)=>{
        const t=i/24000
        return Math.round(6000*Math.min(1,i/240,(frames-1-i)/240)*Math.sin(2*Math.PI*(frequency*t+20*t*t)))
      })
      const encode=s=>btoa(Array.from(new Uint8Array(s.buffer),x=>String.fromCharCode(x)).join(""))
      const old=signal(430,15360),next=signal(1120,15360)
      const anchor=Math.ceil((ctx.currentTime+.15)*48000)
      const play=(pcm,when)=>{
        const buffer=ctx.createBuffer(1,pcm.length,24000)
        buffer.getChannelData(0).set(Float32Array.from(pcm,x=>x/32768))
        const node=ctx.createBufferSource()
        node.buffer=buffer
        node.connect(outgoing)
        node.start(when)
      }
      play(old,anchor/48000)
      // RTP arrival is not proof of rendering. Anchor the trigger only after
      // the receiver worklet saw sustained, non-silent old-reply samples.
      // No replacement has been sent at this point.
      try {
        await until(()=>audibleBlocks>=12,"old reply never rendered in Chromium")
      } catch(error) {
        const summaries=await Promise.all([a,b].map(async peer=>[...(await peer.getStats()).values()]
          .filter(x=>["media-source","inbound-rtp","outbound-rtp","transport"].includes(x.type))
          .map(x=>({type:x.type,dtlsState:x.dtlsState,packetsSent:x.packetsSent,
            packetsReceived:x.packetsReceived,totalAudioEnergy:x.totalAudioEnergy,
            totalSamplesDuration:x.totalSamplesDuration,trackIdentifier:x.trackIdentifier}))))
        throw Error(String(error)+" "+JSON.stringify({windows:windows.length,audibleBlocks,
          context:ctx.state,receiverMuted:remote.muted,stats:summaries}))
      }
      const triggerFrame=Math.round(ctx.currentTime*ctx.sampleRate)
      const beforeNext=audibleBlocks
      play(next,Math.max(ctx.currentTime+.75,anchor/48000+1.35))
      await wait(2100)
      if(audibleBlocks<=beforeNext)throw Error("no rendered energy after scheduling next reply")
      const stats=await b.getStats()
      const inbound=[...stats.values()].find(x=>x.type==="inbound-rtp" && x.kind==="audio" && x.packetsReceived>0)
      const codec=inbound && stats.get(inbound.codecId)?.mimeType
      if(codec?.toLowerCase()!=="audio/opus")throw Error("No received Opus RTP")
      const id="7".repeat(32)
      return {codec,packets:inbound.packetsReceived,audibleBlocks,windowCount:windows.length,
        witness:{captureId:id,path:"native",clockId:"chromium-render",sampleRate:48000,
          triggerFrames:[triggerFrame],cancelledReplyId:1,windows},
        reference:{captureId:id,path:"native",complete:true,sampleRate:24000,frames:old.length+next.length,
          chunks:[{sourceStartFrame:0,replyId:1,pcm16:encode(old)},{sourceStartFrame:old.length,replyId:2,pcm16:encode(next)}]}}
    } finally { a.close();b.close();receiverElement?.remove();await ctx.close() }
  })
  const row={codec:frame.codec,packets:frame.packets,audibleBlocks:frame.audibleBlocks,windowCount:frame.windowCount,triggerFrame:frame.witness.triggerFrames[0]}
  evidence.trials.push(row)
  try {
    const result=attributeRenderedVoice(frame.witness,frame.reference)
    row.attributed=true
    row.interruptResidualMs=result.interruptResidualMs
    row.oldAfterNew=result.oldAfterNew
    if(row.oldAfterNew)process.exitCode=1
  } catch(error) {
    row.attributed=false
    row.reason=String(error)
    process.exitCode=1
  }
} catch(error) {
  evidence.error=String(error)
  process.exitCode=1
} finally {
  await browser?.close()
  await new Promise(resolve=>server.close(resolve))
  writeFileSync("browser-opus-attribution.json",JSON.stringify(evidence,null,2))
  console.log(JSON.stringify(evidence))
}
