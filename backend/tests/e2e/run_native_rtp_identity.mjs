import {chromium} from 'playwright'
import {writeFileSync} from 'node:fs'
const browser=await chromium.launch({args:['--autoplay-policy=no-user-gesture-required']})
const trials=[]
try{
 for(let repeat=1;repeat<=6;repeat++){
  let page=null;const browserErrors=[]
  try{
   page=await browser.newPage();page.on('pageerror',e=>browserErrors.push(String(e)));page.on('console',m=>{if(m.type()==='error')browserErrors.push(m.text())});
   await page.goto('http://127.0.0.1:8797/')
   const result=await page.evaluate(async()=>{
    const rows=[],states=[],tracks=[],stats=[],errors=[];let pc=null,worker=null,audio=null,sender=null,error=null;const session=crypto.randomUUID(),wait=ms=>new Promise(r=>setTimeout(r,ms));
    try{
    if(!('RTCRtpScriptTransform' in window))throw Error('encoded transform unsupported')
    pc=new RTCPeerConnection({iceServers:[]});worker=new Worker('/identity-worker.js');worker.onerror=e=>errors.push({stage:'worker',error:e.message});worker.onmessageerror=()=>errors.push({stage:'worker',error:'messageerror'});
    const state=()=>states.push({at:performance.now(),connection:pc.connectionState,ice:pc.iceConnectionState,gathering:pc.iceGatheringState,signaling:pc.signalingState});for(const name of ['connectionstatechange','iceconnectionstatechange','icegatheringstatechange','signalingstatechange'])pc.addEventListener(name,state);state()
    worker.onmessage=e=>rows.push(e.data)
    audio=document.createElement('audio');audio.autoplay=true;document.body.append(audio)
    pc.ontrack=e=>{tracks.push({id:e.track.id,kind:e.track.kind,muted:e.track.muted});audio.srcObject=new MediaStream([e.track]);audio.play().catch(e=>errors.push({stage:'play',error:String(e)}))};
     const offer=await fetch('/server-offer',{method:'POST',headers:{'content-type':'application/json'},
      body:JSON.stringify({session}),signal:AbortSignal.timeout(15000)})
     if(!offer.ok)throw Error('server offer '+offer.status)
     await pc.setRemoteDescription(await offer.json())
     const transceiver=pc.getTransceivers().find(t=>t.receiver.track.kind==='audio')
     if(!transceiver)throw Error('server offer omitted audio')
     transceiver.receiver.transform=new RTCRtpScriptTransform(worker)
     await pc.setLocalDescription(await pc.createAnswer())
     for(let i=0;i<200&&pc.iceGatheringState!=='complete';i++)await wait(20)
     if(pc.iceGatheringState!=='complete')throw Error('answer ICE gather timeout')
     const answer=await fetch('/answer/'+session,{method:'POST',headers:{'content-type':'application/json'},
      body:JSON.stringify(pc.localDescription),signal:AbortSignal.timeout(5000)})
     if(!answer.ok||!(await answer.json()).accepted)throw Error('browser answer not accepted')
     const waitStage=async(name,deadline,ready)=>{
      const end=performance.now()+deadline
      while(!ready()){
       if(pc.connectionState==='failed'||pc.connectionState==='closed')
        throw Error(name+': peer '+pc.connectionState)
       if(performance.now()>=end)throw Error(name+': deadline exceeded')
       await wait(20)
      }
      states.push({at:performance.now(),stage:name,connection:pc.connectionState,ice:pc.iceConnectionState})
     }
     await waitStage('transport connected',12000,()=>pc.connectionState==='connected')
     await waitStage('encoded RTP observed',4000,()=>rows.filter(r=>r.digest).length>=10)
     for(let generation=2;generation<=3;generation++){
      const cut=await fetch('/cut/'+session,{method:'POST',signal:AbortSignal.timeout(5000)})
      if(!cut.ok||(await cut.json()).generation!==generation)throw Error('cut not acknowledged for generation '+generation)
      await wait(450)
     }
    }catch(e){error=String(e)}finally{
     if(pc){try{for(const s of (await pc.getStats()).values())stats.push({...s})}catch(e){errors.push({stage:'stats',error:String(e)})}}
     try{const res=await fetch('/evidence/'+session,{signal:AbortSignal.timeout(5000)});if(!res.ok)throw Error('evidence HTTP '+res.status);sender=await res.json()}catch(e){errors.push({stage:'sender-evidence',error:String(e)})}
     pc?.close();worker?.terminate();audio?.remove()
    }return {session,rows,sender,states,tracks,stats,errors,error}
   })
   const matches=result.rows.filter(r=>r.digest).map(r=>{
    const candidates=(result.sender?.packets??[]).filter(p=>p.ssrc===r.ssrc&&p.timestamp===r.timestamp&&p.digest===r.digest&&(r.sequence===null||p.sequence===r.sequence))
    return {receiver:r,candidates:candidates.length,generation:candidates.length===1?candidates[0].generation:null}
   })
   trials.push({repeat,...result,browserErrors,matches,transportIdentityMatched:matches.filter(m=>m.candidates===1).length,generationProvenanceEstablished:matches.filter(m=>m.candidates===1&&m.generation!==null).length})
  }catch(e){trials.push({repeat,error:String(e),browserErrors})}finally{await page?.close();writeFileSync('native-rtp-identity.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,complete:false,promotionEligible:false,trials},null,2))}
 }
 const complete=trials.length===6&&trials.every(t=>!t.error&&t.matches?.length>=10&&t.sender&&!t.sender.errors.length&&!t.errors.length&&!t.rows.some(r=>r.error)&&t.sender.cuts.length===2)
 const identityFeasible=complete&&trials.every(t=>t.matches.every(m=>m.candidates===1))
 writeFileSync('native-rtp-identity.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,complete,identityFeasible,generationFeasible:false,promotionEligible:false,trials},null,2))
 if(!identityFeasible)process.exitCode=1
}finally{await browser.close()}
