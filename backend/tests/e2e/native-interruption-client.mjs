import { PipecatClient } from "@pipecat-ai/client-js"
import { SmallWebRTCTransport } from "@pipecat-ai/small-webrtc-transport"
import { bindReplacementRoute, applyNativeReceiverTarget } from "./native-split-reply-route.mjs"
window.runReference=async(config={})=>{
 const ctx=new AudioContext({sampleRate:48000});await ctx.resume()
 const dst=ctx.createMediaStreamDestination(),osc=ctx.createOscillator(),gain=ctx.createGain()
 osc.frequency.value=440;gain.gain.value=0;osc.connect(gain).connect(dst);osc.start()
 const original=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices)
 navigator.mediaDevices.getUserMedia=async constraints=>constraints.audio&&!constraints.video?dst.stream:original(constraints)
 const samples=[],localSamples=[],pcs=[],transportSnapshots=[]
 const Original=window.RTCPeerConnection
 let splitRx=null, splitActive=null, splitApply=null, splitElement=null, splitSource=null, splitError=null
 window.RTCPeerConnection=class extends Original{
  constructor(...args){super(...args);pcs.push(this)}
  createOffer(...args){
   if(config.splitReply && !splitRx)splitRx=this.addTransceiver('audio',{direction:'recvonly'})
   return super.createOffer(...args)
  }
  createDataChannel(...args){
   const channel=super.createDataChannel(...args)
   if(config.splitReply) channel.addEventListener('message',({data})=>{
    if(typeof data!=="string" || !data.includes("qa-reply-switch"))return
    try{
     const msg=JSON.parse(data)
     if(msg?.type==='qa-reply-switch'){
      const at=splitApply?.(msg)??null
      if(at===null)splitError='unexpected or unbound reply switch'
      else splitActive={at,mid:msg.mid,perfMs:performance.now()}
     }
    }catch(e){splitError=String(e)}
   })
   return channel
  }
 }
 const energy=(x,hz)=>{let re=0,im=0,norm=0;for(let i=0;i<x.length;i++){const w=.5-.5*Math.cos(2*Math.PI*i/(x.length-1)),v=x[i]*w,a=2*Math.PI*hz*i/ctx.sampleRate;re+=v*Math.cos(a);im+=v*Math.sin(a);norm+=w}return 2*Math.hypot(re,im)/norm}
 const tap=(src,rows)=>{const node=ctx.createScriptProcessor(1024,1,1),silent=ctx.createGain();silent.gain.value=0;src.connect(node).connect(silent).connect(ctx.destination);node.onaudioprocess=e=>{const x=e.inputBuffer.getChannelData(0);let sum=0,c=0;for(let i=1;i<x.length;i++){sum+=x[i]*x[i];if(x[i-1]<=0&&x[i]>0)c++}rows.push({t:ctx.currentTime*1000,callbackPerfMs:performance.now(),playbackTime:e.playbackTime*1000,oldEnergy:energy(x,1100),newEnergy:energy(x,1700),rms:Math.sqrt(sum/x.length),hz:c*ctx.sampleRate/x.length})}}
 tap(ctx.createMediaStreamSource(dst.stream),localSamples)
 const preGateSamples=[],workletSamples=[],receiverSnapshots=[];let statsTimer=null,workletNode=null,preGateNode=null,statsBusy=false,statsError=null
 let nativeAlignedNode=null, nativeAlignedArm=null
 const nativeAlignedBins=[], nativeAlignedErrors=[]
 let receiverGate=null;const gateEvents=[],gateClassifications=[],gateSnapshots=[];let gateSnapshotResolve=null
 let remote=false, remoteTrack=null, remoteElement=null; const trackEvents=[]
 const client=new PipecatClient({transport:new SmallWebRTCTransport(),enableMic:true,enableCam:false,callbacks:{onTrackStarted:(track,participant)=>{trackEvents.push({kind:track.kind,id:track.id,local:participant?.local??null});}}})
 const wait=ms=>new Promise(r=>setTimeout(r,ms)),now=()=>ctx.currentTime*1000
 let first=null,interrupt=null,error=null,clockSync=null,firstPerfMs=null,interruptPerfMs=null
 let beforeSync=null,afterSync=null
 const probeClock=async()=>{const rows=[];for(let i=0;i<(config.latencyStages?9:5);i++){const before=performance.now();const v=await(await fetch('/clock',{cache:'no-store'})).json();rows.push({before,after:performance.now(),server:v.monotonicMs})}return rows}
 try{
  await Promise.race([client.connect({connection_url:location.origin+"/offer?"+new URLSearchParams({...config.chunkMs?{chunk_ms:String(config.chunkMs)}:{},sender_clear:String(config.senderClear===true),split_reply:String(config.splitReply===true),confirmation_frames:String(config.confirmationFrames??3)})}),wait(15000).then(()=>{throw Error("SDK connection timeout")})])
  await wait(400)
  const receiver=pcs.flatMap(pc=>pc.getReceivers()).find(r=>r.track?.kind==="audio"&&r.track.readyState==="live")
  if(!receiver)throw Error("missing native remote receiver")
  remoteTrack=receiver.track;remote=true
  const appliedTargetMs=applyNativeReceiverTarget(receiver,config.targetMs)
  const appliedReplacementTargetMs=config.splitReply?applyNativeReceiverTarget(splitRx?.receiver,config.targetMs):null
  config={...config,appliedTargetMs,appliedReplacementTargetMs}
  const stream=new MediaStream([remoteTrack]);remoteElement=document.createElement("audio");remoteElement.srcObject=stream;remoteElement.autoplay=true;document.body.append(remoteElement);await remoteElement.play()
  // Both measurement taps share one AudioContext and its sample-frame clock.
  const inputSource=ctx.createMediaStreamSource(stream)
 let remoteSource=inputSource
 if(config.splitReply){
  if(!splitRx?.mid || splitRx.receiver.track.id===remoteTrack.id || config.receiverGate) throw Error('invalid negotiated split route')
  const splitStream=new MediaStream([splitRx.receiver.track])
  splitElement=document.createElement("audio");splitElement.srcObject=splitStream;splitElement.volume=0
  document.body.append(splitElement);await Promise.race([splitElement.play(),wait(2000).then(()=>{throw Error("replacement receiver activation timeout")})]);splitElement.muted=true
  remoteElement.muted=true
  splitSource=ctx.createMediaStreamSource(splitStream)
  const old=ctx.createGain(),next=ctx.createGain(),bus=ctx.createGain()
  old.gain.value=1;next.gain.value=0;bus.gain.value=1
  inputSource.connect(old).connect(bus);splitSource.connect(next).connect(bus)
  bus.connect(ctx.destination)
  splitApply=bindReplacementRoute({mid:splitRx.mid,oldGain:old.gain,nextGain:next.gain,context:ctx})
  remoteSource=bus
 }
  if(config.preGateTap){
   await ctx.audioWorklet.addModule('/reference-worklet.js')
   preGateNode=new AudioWorkletNode(ctx,'reference-measurement')
   const silent=ctx.createGain();silent.gain.value=0
   remoteSource.connect(preGateNode).connect(silent).connect(ctx.destination)
   preGateNode.port.onmessage=e=>preGateSamples.push({...e.data,receivedPerfMs:performance.now()})
  }
  if(config.receiverGate){
   // Synthetic-only: actual downstream audio is routed through the gate;
   // the HTML element must not provide a bypass around the measured output.
   remoteElement.muted=true
   await ctx.audioWorklet.addModule('/reference-gate.js')
   receiverGate=new AudioWorkletNode(ctx,'reference-generation-gate',{outputChannelCount:[1]})
   receiverGate.port.onmessage=e=>{if(e.data?.type==='classification')gateClassifications.push(e.data);else if(e.data?.type==='diagnosticSnapshot'){gateSnapshots.push(e.data);gateSnapshotResolve?.()}else gateEvents.push(e.data)}
   remoteSource.connect(receiverGate)
   receiverGate.connect(ctx.destination)
   tap(receiverGate,samples)
  }else tap(remoteSource,samples)
  if(config.worklet){
   await ctx.audioWorklet.addModule('/reference-worklet.js');workletNode=new AudioWorkletNode(ctx,'reference-measurement');const silent=ctx.createGain();silent.gain.value=0;(receiverGate??remoteSource).connect(workletNode).connect(silent).connect(ctx.destination);workletNode.port.onmessage=e=>workletSamples.push({...e.data,receivedPerfMs:performance.now()});
   const snapshot=async()=>{if(statsBusy)return;statsBusy=true;try{const requestedPerfMs=performance.now();for(const pc of pcs){const report=await pc.getStats();const rows=[];for(const s of report.values()){if(['inbound-rtp','outbound-rtp','remote-inbound-rtp','remote-outbound-rtp','candidate-pair','transport','codec','media-playout'].includes(s.type))rows.push({...s})}transportSnapshots.push({requestedPerfMs,receivedPerfMs:performance.now(),audioContextMs:now(),rows})}for(const s of (await receiver.getStats()).values())if(s.type==='inbound-rtp'&&s.kind==='audio')receiverSnapshots.push({perfMs:performance.now(),timestamp:s.timestamp,id:s.id,delay:s.jitterBufferDelay,emitted:s.jitterBufferEmittedCount,packetsReceived:s.packetsReceived,bytesReceived:s.bytesReceived,totalSamplesReceived:s.totalSamplesReceived,lastPacketReceivedTimestamp:s.lastPacketReceivedTimestamp,target:s.jitterBufferTargetDelay,minimum:s.jitterBufferMinimumDelay,concealed:s.concealedSamples,packetsLost:s.packetsLost})}catch(e){statsError=String(e)}finally{statsBusy=false}};await snapshot();statsTimer=setInterval(snapshot,20)
  }
  if(config.alignedSourceClock){
   await ctx.audioWorklet.addModule('/reference-worklet.js')
   const width=Math.round(ctx.sampleRate*.01)
   nativeAlignedArm=(Math.ceil(ctx.currentTime*ctx.sampleRate/width)+40)*width
   nativeAlignedNode=new AudioWorkletNode(ctx,'reference-aligned-measurement',{
    numberOfInputs:2,numberOfOutputs:1,outputChannelCount:[1],
    processorOptions:{startFrame:nativeAlignedArm,taps:2,tonePairs:[[800,1200],[1100,1700]]}
   })
   nativeAlignedNode.port.onmessage=({data})=>{
    if(data.type==='aligned-bin')nativeAlignedBins.push(data.rows)
    if(data.type==='clock-error')nativeAlignedErrors.push(data)
   }
   // The source witness taps the actual synthetic input feeding WebRTC;
   // the receiver witness is passive and does not own physical playback.
   gain.connect(nativeAlignedNode,0,0)
   ;(receiverGate??remoteSource).connect(nativeAlignedNode,0,1)
   nativeAlignedNode.connect(ctx.destination)
   await wait(550)
   if(nativeAlignedErrors.length||nativeAlignedBins.length<5)throw Error('native aligned source clock did not arm')
  }
  const probes=await probeClock()
  const sync=probes.map(({before,after,server})=>({offsetMs:server-(before+after)/2,rttMs:after-before,uncertaintyMs:(after-before)/2}))
  clockSync=sync.sort((a,b)=>a.rttMs-b.rttMs)[0]
  if(config.latencyStages)beforeSync=probes
  firstPerfMs=performance.now();first=now();gain.gain.value=.3;await wait(180);gain.gain.value=0
  for(let i=0;!samples.some(s=>s.t>=first&&s.oldEnergy>.015&&s.oldEnergy>2*s.newEnergy)&&i<100;i++)await wait(20)
  if(!samples.some(s=>s.t>=first&&s.oldEnergy>.015&&s.oldEnergy>2*s.newEnergy))throw Error("first tone not received")
  if(config.negativeProbe){osc.frequency.value=1200;gain.gain.value=.3;await wait(100);gain.gain.value=0;await wait(100)}
  interruptPerfMs=performance.now();interrupt=now();
  if(receiverGate) receiverGate.port.postMessage({type:'cut',generation:2})
  osc.frequency.value=800;gain.gain.value=.3;await wait(180);gain.gain.value=0;await wait(2600)
 }catch(e){error=String(e)}
 try{
 if(statsTimer!==null)clearInterval(statsTimer)
 if(config.latencyStages)afterSync=await probeClock()
 const stats=[];for(const pc of pcs)for(const s of (await pc.getStats()).values())if(["inbound-rtp","outbound-rtp"].includes(s.type)&&s.kind==="audio")stats.push({type:s.type,packetsReceived:s.packetsReceived,packetsSent:s.packetsSent,packetsLost:s.packetsLost,jitter:s.jitter,totalAudioEnergy:s.totalAudioEnergy,totalSamplesDuration:s.totalSamplesDuration,audioLevel:s.audioLevel,jitterBufferDelay:s.jitterBufferDelay,jitterBufferTargetDelay:s.jitterBufferTargetDelay,jitterBufferMinimumDelay:s.jitterBufferMinimumDelay,jitterBufferEmittedCount:s.jitterBufferEmittedCount,concealedSamples:s.concealedSamples,totalSamplesReceived:s.totalSamplesReceived})
 if(receiverGate){await Promise.race([new Promise(resolve=>{gateSnapshotResolve=resolve;receiverGate.port.postMessage({type:'snapshot'})}),wait(500)]);gateSnapshotResolve=null}
 const scheduling=(rows,clockKey,frameKey)=>{
  const deltas=rows.slice(1).map((r,i)=>(r[clockKey]-rows[i][clockKey])-(r[frameKey]-rows[i][frameKey])).filter(Number.isFinite).map(Math.abs).sort((a,b)=>a-b)
  return {count:deltas.length,p50:deltas.length?deltas[Math.ceil(deltas.length*.5)-1]:null,p95:deltas.length?deltas[Math.ceil(deltas.length*.95)-1]:null,max:deltas.length?deltas.at(-1):null}
 }
 const schedulingDiagnostics={browser:scheduling(samples,'callbackPerfMs','playbackTime'),worklet:scheduling(workletSamples,'receivedPerfMs','startMs')}
 const replacementInbound=[]
 if(config.splitReply){
  for(const row of (await splitRx.receiver.getStats()).values())if(row.type==='inbound-rtp'&&row.kind==='audio'){
   const {id,mid,packetsReceived,packetsLost,jitterBufferDelay,jitterBufferEmittedCount,jitterBufferTargetDelay,jitterBufferMinimumDelay,concealedSamples}=row
   replacementInbound.push({id,mid,packetsReceived,packetsLost,jitterBufferDelay,jitterBufferEmittedCount,jitterBufferTargetDelay,jitterBufferMinimumDelay,concealedSamples})
  }
 }
 const server=await (await fetch("/observations")).json()
 const a=samples.filter(s=>first!==null&&s.t>=first&&s.oldEnergy>.015&&s.oldEnergy>2*s.newEnergy),b=samples.filter(s=>interrupt!==null&&s.t>=interrupt&&s.newEnergy>.015&&s.newEnergy>2*s.oldEnergy)
 const wa=workletSamples.filter(s=>first!==null&&s.startMs>=first&&s.oldEnergy>.015&&s.oldEnergy>2*s.newEnergy),wb=workletSamples.filter(s=>interrupt!==null&&s.startMs>=interrupt&&s.newEnergy>.015&&s.newEnergy>2*s.oldEnergy)
 const workletMetrics={firstAudioMs:wa.length?wa[0].startMs-first:null,interruptResidualMs:wa.length&&interrupt!==null?Math.max(0,wa.at(-1).endMs-interrupt):null,secondAudioMs:wb.length?wb[0].startMs-interrupt:null,secondGapMs:wb.length?Math.max(0,...wb.slice(1).map((s,i)=>s.startMs-wb[i].endMs)):null,secondToneSpanMs:wb.length?wb.at(-1).endMs-wb[0].startMs:null,oldToneAfterSecond:wb.length?wa.some(s=>s.startMs>=wb[0].startMs):null}
 return {splitActive,splitError,replacementInbound,beforeSync,afterSync,nativeAlignedArm,nativeAlignedBins,nativeAlignedErrors,transportSnapshots,gateEvents,gateClassifications,gateSnapshots,schedulingDiagnostics,preGateSamples,workletSamples,workletMetrics,receiverSnapshots,statsError,config,error,first,interrupt,firstPerfMs,interruptPerfMs,clockSync,firstAudioMs:a.length?a[0].t-first:null,interruptResidualMs:a.length&&interrupt!==null?Math.max(0,a.at(-1).t-interrupt):null,secondAudioMs:b.length?b[0].t-interrupt:null,secondToneSpanMs:b.length?b.at(-1).t-b[0].t:null,oldToneAfterSecond:b.length?a.some(s=>s.t>b[0].t):null,secondGapMs:b.length?Math.max(0,...b.slice(1).map((s,i)=>s.t-b[i].t-1024/ctx.sampleRate*1000)):null,inbound:stats.filter(s=>s.type==="inbound-rtp"),stats,server,samples,localSamples,trackEvents,remoteTrack:remoteTrack?{id:remoteTrack.id,enabled:remoteTrack.enabled,muted:remoteTrack.muted,readyState:remoteTrack.readyState}:null}
 }finally{if(statsTimer!==null)clearInterval(statsTimer);nativeAlignedNode?.disconnect();workletNode?.disconnect();preGateNode?.disconnect();receiverGate?.disconnect();remoteElement?.remove();splitElement?.remove();await client.disconnect().catch(()=>{});navigator.mediaDevices.getUserMedia=original;window.RTCPeerConnection=Original;await ctx.close()}
}
