import {chromium} from 'playwright'
import {readFileSync,writeFileSync} from 'node:fs'
const source=readFileSync(new URL('./reference-media-identity.mjs',import.meta.url),'utf8')
const browser=await chromium.launch({args:['--autoplay-policy=no-user-gesture-required']})
const trials=[]
try{
 for(let repeat=1;repeat<=20;repeat++)for(const fence of repeat%2?[false,true]:[true,false]){
  const page=await browser.newPage()
  try{
   await page.goto('http://127.0.0.1:8797/')
   const result=await page.evaluate(async({source,fence})=>{
    const {Receiver}=await import(URL.createObjectURL(new Blob([source],{type:'text/javascript'})))
    const a=new RTCPeerConnection(),b=new RTCPeerConnection()
    const tx=a.createDataChannel('reference-pcm',{ordered:true})
    const session=crypto.randomUUID(),receiver=new Receiver(session)
    const context=new AudioContext({sampleRate:48000});await context.resume()
    const nodes=new Set();let next=0,cutAt=null,oldEnd=0,newStart=null,newEnd=null,maxGap=0,oldAfterCut=0,accepted=0
    const start=performance.now(),wait=ms=>new Promise(r=>setTimeout(r,ms))
    const deadline=async(p)=>{for(let i=0;i<500&&!p();i++)await wait(10);if(!p())throw Error('timeout')}
    a.onicecandidate=e=>{if(e.candidate)b.addIceCandidate(e.candidate).catch(()=>{})}
    b.onicecandidate=e=>{if(e.candidate)a.addIceCandidate(e.candidate).catch(()=>{})}
    b.ondatachannel=e=>{e.channel.onmessage=event=>{
      const m=JSON.parse(event.data)
      if(m.type==='pcm')m.samples=Float32Array.from(m.samples)
      if(!receiver.accept(m))return
      if(m.type!=='pcm')return
      const samples=receiver.pull(),buffer=context.createBuffer(1,samples.length,48000)
      buffer.copyToChannel(samples,0)
      const node=context.createBufferSource();node.buffer=buffer;node.connect(context.destination)
      const at=Math.max(context.currentTime+.005,next)
      next=at+buffer.duration;nodes.add(node);node.onended=()=>nodes.delete(node)
      node.start(at)
      if(m.generation===1){oldEnd=next;if(cutAt!==null)oldAfterCut++}
      else{accepted++;if(newStart===null)newStart=at;else maxGap=Math.max(maxGap,at-newEnd);newEnd=next}
    }}
    try{
      await a.setLocalDescription(await a.createOffer());await b.setRemoteDescription(a.localDescription)
      await b.setLocalDescription(await b.createAnswer());await a.setRemoteDescription(b.localDescription)
      await deadline(()=>tx.readyState==='open')
      const send=(m)=>{if(tx.bufferedAmount>256000)throw Error('sender backlog');tx.send(JSON.stringify({session,...m}))}
      const pcm=(generation,seq)=>({type:'pcm',generation,seq,samples:Array.from({length:960},(_,i)=>.1*Math.sin((seq*960+i)*.12))})
      send({type:'begin',generation:1})
      for(let i=0;i<12;i++){send(pcm(1,i));await wait(10)}
      await deadline(()=>oldEnd>context.currentTime)
      cutAt=context.currentTime
      if(fence){receiver.cut();for(const node of nodes)node.stop();nodes.clear();next=cutAt;oldEnd=cutAt}
      // In-flight original media deliberately arrives after local interruption.
      send(pcm(1,12));await wait(30);send({type:'begin',generation:2})
      for(let i=0;i<100;i++){send(pcm(2,i));await wait(20)}
      await deadline(()=>accepted===100)
      await wait(150)
      return {residualMs:Math.max(0,(oldEnd-cutAt)*1000),secondAudioMs:(newStart-cutAt)*1000,secondGapMs:maxGap*1000,oldAfterCut,accepted,elapsedMs:performance.now()-start}
    }finally{tx.close();a.close();b.close();await context.close()}
   },{source,fence})
   trials.push({repeat,fence,...result})
  }catch(e){trials.push({repeat,fence,error:String(e)})}finally{await page.close()}
 }
 const candidate=trials.filter(t=>t.fence),baseline=trials.filter(t=>!t.fence)
 const percentile=(rows,key,q)=>{const values=rows.map(t=>t[key]).sort((a,b)=>a-b);return values[Math.ceil(values.length*q)-1]}
 const valid=rows=>rows.length===20&&rows.every(t=>!t.error&&['residualMs','secondAudioMs','secondGapMs'].every(k=>Number.isFinite(t[k]))&&t.accepted===100)
 const passed=valid(candidate)&&valid(baseline)&&candidate.every(t=>t.residualMs<=300&&t.oldAfterCut===0)&&['secondAudioMs','secondGapMs'].every(k=>[.5,.95].every(q=>percentile(candidate,k,q)<=percentile(baseline,k,q)))
 writeFileSync('reference-media-identity-paired.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,transport:'WebRTC ordered data channel PCM',measurement:'scheduled WebAudio timestamps, not physical acoustic output',promotionEligible:false,passed,trials},null,2))
 if(!passed)throw Error('reference identity screening failed')
}finally{await browser.close()}
