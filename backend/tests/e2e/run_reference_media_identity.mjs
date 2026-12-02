import {chromium} from 'playwright'
import {readFileSync,writeFileSync} from 'node:fs'
const source=readFileSync(new URL('./reference-media-identity.mjs',import.meta.url),'utf8')
const browser=await chromium.launch({args:['--autoplay-policy=no-user-gesture-required']})
const trials=[]
const repeats=process.env.REFERENCE_REPEAT==='3'?3:20
const output=process.env.REFERENCE_OUTPUT||'reference-media-identity-paired.json'
try{
 for(let repeat=1;repeat<=repeats;repeat++)for(const fence of repeat%2?[false,true]:[true,false]){
  const page=await browser.newPage()
  try{
   await page.goto('http://127.0.0.1:8797/')
   const result=await page.evaluate(async({source,fence})=>{
    const {Receiver,encode,decode,boundedSend,generationSlot,paceMedia}=await import(URL.createObjectURL(new Blob([source],{type:'text/javascript'})))
    const a=new RTCPeerConnection(),b=new RTCPeerConnection()
    const tx=a.createDataChannel('reference-pcm',{ordered:true})
    const session=crypto.randomUUID().replaceAll('-',''),receiver=new Receiver(session)
    const context=new AudioContext({sampleRate:48000});await context.resume()
    await context.audioWorklet.addModule('/reference-worklet.js')
    const bus=context.createGain(),tap=new AudioWorkletNode(context,'reference-measurement'),silent=context.createGain(),rendered=[]
    silent.gain.value=0;bus.connect(context.destination);bus.connect(tap).connect(silent).connect(context.destination);tap.port.onmessage=e=>rendered.push(e.data)
    let fault=null,maxHorizon=0,maxBuffered=0,activeGeneration=1
    const arrivals=[],senderTrace=[];let firstSentAt=null
    const nodes=new Set();let next=0,cutAt=null,oldEnd=0,newStart=null,newEnd=null,maxGap=0,oldAfterCut=0,accepted=0
    const start=performance.now(),wait=ms=>new Promise(r=>setTimeout(r,ms))
    const deadline=async(p)=>{for(let i=0;i<500&&!p();i++)await wait(10);if(!p())throw Error('timeout')}
    a.onicecandidate=e=>{if(e.candidate)b.addIceCandidate(e.candidate).catch(()=>{})}
    b.onicecandidate=e=>{if(e.candidate)a.addIceCandidate(e.candidate).catch(()=>{})}
    b.ondatachannel=e=>{e.channel.binaryType='arraybuffer';e.channel.onmessage=event=>{
      const m=decode(event.data)
      if(!m){fault='invalid envelope';return}
      if(!receiver.accept(m))return
      if(m.type!=='pcm')return
      const samples=receiver.pull(),buffer=context.createBuffer(1,samples.length,48000)
      buffer.copyToChannel(samples,0)
      const node=context.createBufferSource();node.buffer=buffer;node.connect(bus)
      const arrival=context.currentTime
      const at=generationSlot(arrival,next,fence&&m.generation===2&&m.seq===0)
      arrivals.push({generation:m.generation,seq:m.seq,arrival,previousEnd:next,scheduledAt:at})
      if(at===null){receiver.cut();fault='playback horizon exceeded';return}
      maxHorizon=Math.max(maxHorizon,at+buffer.duration-context.currentTime)
      next=at+buffer.duration;nodes.add(node);node.onended=()=>nodes.delete(node)
      node.start(at)
      if(m.generation===1){oldEnd=next;if(cutAt!==null)oldAfterCut++}
      else{accepted++;if(newStart===null)newStart=at;else maxGap=Math.max(maxGap,at-newEnd);newEnd=next}
    }}
    try{
      await a.setLocalDescription(await a.createOffer());await b.setRemoteDescription(a.localDescription)
      await b.setLocalDescription(await b.createAnswer());await a.setRemoteDescription(b.localDescription)
      await deadline(()=>tx.readyState==='open')
      const send=async(m,injected=false)=>{const bytes=encode({session,...m}),started=performance.now(),before=tx.bufferedAmount;const ok=await boundedSend(tx,bytes,()=>injected||m.generation===activeGeneration);senderTrace.push({generation:m.generation,seq:m.seq??null,type:m.type,started,waitMs:performance.now()-started,before,after:tx.bufferedAmount,ok});maxBuffered=Math.max(maxBuffered,tx.bufferedAmount);if(!ok)throw Error('sender cancelled or backpressure deadline');return true}
      const pcm=(generation,seq)=>({type:'pcm',generation,seq,samples:Float32Array.from({length:960},(_,i)=>.1*Math.sin(2*Math.PI*(generation===1?1100:1700)*(seq*960+i)/48000))})
      firstSentAt=context.currentTime;await send({type:'begin',generation:1})
      if(!await paceMedia({count:12,allowed:()=>activeGeneration===1,send:i=>send(pcm(1,i))}))throw Error('initial pacing cancelled')
      await deadline(()=>oldEnd>context.currentTime)
      cutAt=context.currentTime
      if(fence){receiver.cut();for(const node of nodes)node.stop();nodes.clear();next=cutAt;oldEnd=cutAt}
      // In-flight original media deliberately arrives after local interruption.
      activeGeneration=2;await send(pcm(1,12),true);await wait(30);await send({type:'begin',generation:2})
      if(!await paceMedia({count:100,allowed:()=>activeGeneration===2,send:i=>send(pcm(2,i))}))throw Error('replacement pacing cancelled')
      await deadline(()=>accepted===100)
      await wait(350)
      if(fault)throw Error(fault)
      const old=rendered.filter(s=>s.oldEnergy>.015&&s.oldEnergy>2*s.newEnergy),fresh=rendered.filter(s=>s.newEnergy>.015&&s.newEnergy>2*s.oldEnergy)
      if(!old.length||!fresh.length)throw Error('missing rendered audio')
      const residualMs=Math.max(0,old.at(-1).endMs-cutAt*1000),secondAudioMs=fresh[0].startMs-cutAt*1000,secondGapMs=Math.max(0,...fresh.slice(1).map((s,i)=>s.startMs-fresh[i].endMs))
      return {residualMs,secondAudioMs,secondGapMs,firstAudioMs:old[0].startMs-firstSentAt*1000,arrivals,senderTrace,renderedSpanMs:fresh.at(-1).endMs-fresh[0].startMs,oldAfterNew:old.some(s=>s.startMs>=fresh[0].startMs),oldAfterCut,accepted,maxHorizon,maxBuffered,rendered,elapsedMs:performance.now()-start}
    }catch(e){return {error:String(e),arrivals,senderTrace,maxBuffered,maxHorizon,accepted,oldAfterCut}}finally{tx.close();a.close();b.close();await context.close()}
   },{source,fence})
   trials.push({repeat,fence,...result})
  }catch(e){trials.push({repeat,fence,error:String(e)})}finally{await page.close()}
 }
 const candidate=trials.filter(t=>t.fence),baseline=trials.filter(t=>!t.fence)
 const percentile=(rows,key,q)=>{const values=rows.map(t=>t[key]).sort((a,b)=>a-b);return values[Math.ceil(values.length*q)-1]}
 const valid=rows=>rows.length===repeats&&rows.every(t=>!t.error&&['residualMs','firstAudioMs','secondAudioMs','secondGapMs'].every(k=>Number.isFinite(t[k]))&&t.accepted===100&&t.renderedSpanMs>=1500&&t.secondGapMs<=100&&t.oldAfterNew===false&&t.maxHorizon<=.18&&t.maxBuffered<=8192)
 const passed=valid(candidate)&&valid(baseline)&&candidate.every(t=>t.residualMs<=300&&t.oldAfterCut===0&&t.rendered.every(s=>s.startMs<t.arrivals.find(a=>a.generation===2)?.arrival*1000||s.oldEnergy<=.015))&&['firstAudioMs','secondAudioMs','secondGapMs'].every(k=>[.5,.95].every(q=>percentile(candidate,k,q)<=percentile(baseline,k,q)))
 writeFileSync(output,JSON.stringify({sourceSha:process.env.GITHUB_SHA,transport:'WebRTC ordered data channel PCM',measurement:'post-scheduling WebAudio sample windows, not physical speaker output',promotionEligible:false,passed,trials},null,2))
 if(!passed)throw Error('reference identity screening failed')
}finally{await browser.close()}
