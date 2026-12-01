import {chromium} from 'playwright'
import {writeFileSync} from 'node:fs'
const browser=await chromium.launch({args:['--autoplay-policy=no-user-gesture-required']})
const trials=[]
try{
 for(let repeat=1;repeat<=3;repeat++)for(const mode of (repeat%2?['baseline','lifecycle','encoder-only','rtp-only','full']:['full','rtp-only','encoder-only','lifecycle','baseline']))for(const transform of [false,true]){
  let page=null;const browserErrors=[]
  try{
   page=await browser.newPage();page.on('pageerror',e=>browserErrors.push(String(e)));page.on('console',m=>{if(m.type()==='error')browserErrors.push(m.text())});
   await page.goto('http://127.0.0.1:8797/')
   const result=await page.evaluate(async({mode,transform})=>{
    const rows=[],states=[],tracks=[],stats=[],errors=[];let pc=null,worker=null,audio=null,sender=null,error=null,freeze=null,barrier=null;const session=crypto.randomUUID(),wait=ms=>new Promise(r=>setTimeout(r,ms));
    try{
    if(transform&&!('RTCRtpScriptTransform' in window))throw Error('encoded transform unsupported')
    pc=new RTCPeerConnection({iceServers:[]});worker=transform?new Worker('/identity-worker.js'):null;if(worker){worker.onerror=e=>errors.push({stage:'worker',error:e.message});worker.onmessageerror=()=>errors.push({stage:'worker',error:'messageerror'});}
    const state=()=>states.push({at:performance.now(),connection:pc.connectionState,ice:pc.iceConnectionState,gathering:pc.iceGatheringState,signaling:pc.signalingState});for(const name of ['connectionstatechange','iceconnectionstatechange','icegatheringstatechange','signalingstatechange'])pc.addEventListener(name,state);state()
    if(worker)worker.onmessage=e=>rows.push(e.data)
    const transceiver=pc.addTransceiver('audio',{direction:'recvonly'})
    if(worker)transceiver.receiver.transform=new RTCRtpScriptTransform(worker)
    audio=document.createElement('audio');audio.autoplay=true;document.body.append(audio)
    pc.ontrack=e=>{tracks.push({id:e.track.id,kind:e.track.kind,muted:e.track.muted});audio.srcObject=new MediaStream([e.track]);audio.play().catch(e=>errors.push({stage:'play',error:String(e)}))};
     await pc.setLocalDescription(await pc.createOffer())
     for(let i=0;i<200&&pc.iceGatheringState!=='complete';i++)await wait(20)
     if(pc.iceGatheringState!=='complete')throw Error('ICE gather timeout')
     const response=await fetch('/offer',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({session,mode,sdp:pc.localDescription.sdp,type:pc.localDescription.type})})
     if(!response.ok)throw Error('offer '+response.status)
     await pc.setRemoteDescription(await response.json())
     await wait(4000)
     await fetch('/cut/'+session,{method:'POST'});await wait(450)
     await fetch('/cut/'+session,{method:'POST'});await wait(450)
    }catch(e){error=String(e)}finally{
     const quiet=async()=>{let last=rows.length,stable=performance.now(),deadline=stable+3000;while(performance.now()<deadline){await wait(25);if(rows.length!==last){last=rows.length;stable=performance.now()}if(performance.now()-stable>=300)return}throw Error('capture failed to drain')};
     const ack=async(seal)=>{const id=crypto.randomUUID();worker.postMessage({type:'capture-barrier',id,seal});for(let i=0;i<200;i++){const a=rows.find(r=>r.stage==='capture-barrier'&&r.id===id);if(a)return a;await wait(10)}throw Error('worker capture barrier timeout')};
     try{const res=await fetch('/freeze/'+session,{method:'POST',signal:AbortSignal.timeout(8000)});if(!res.ok)throw Error('freeze HTTP '+res.status);freeze=await res.json();await quiet();if(worker)await ack(false)}catch(e){errors.push({stage:'sender-freeze',error:String(e)})}
     if(pc){try{for(const s of (await pc.getStats()).values())stats.push({...s})}catch(e){errors.push({stage:'stats',error:String(e)})}}
     pc?.close();
     if(worker){try{await quiet();barrier=await ack(true);await wait(100)}catch(e){errors.push({stage:'worker-seal',error:String(e)})}}
     try{const res=await fetch('/evidence/'+session,{signal:AbortSignal.timeout(5000)});if(!res.ok)throw Error('evidence HTTP '+res.status);sender=await res.json()}catch(e){errors.push({stage:'sender-evidence',error:String(e)})}
     worker?.terminate();audio?.remove()
    }return {session,rows,sender,states,tracks,stats,errors,error,freeze,barrier}
   },{mode,transform})
   const matches=result.rows.filter(r=>r.digest).map(r=>{
    const candidates=(result.sender?.packets??[]).filter(p=>p.ssrc===r.ssrc&&p.timestamp===r.timestamp&&p.digest===r.digest&&(r.sequence===null||p.sequence===r.sequence))
    return {receiver:r,candidates:candidates.length,generation:candidates.length===1?candidates[0].generation:null}
   })
   trials.push({repeat,mode,transform,...result,browserErrors,matches,transportIdentityMatched:matches.filter(m=>m.candidates===1).length,generationProvenanceEstablished:matches.filter(m=>m.candidates===1&&m.generation!==null).length})
  }catch(e){trials.push({repeat,mode,transform,error:String(e),browserErrors})}finally{await page?.close();writeFileSync('native-sender-activation.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,complete:false,promotionEligible:false,trials},null,2))}
 }
 const captureOK=t=>!t.error&&!t.errors?.length&&t.freeze?.senderStopped===true&&t.sender?.freeze?.senderStopped===true&&t.freeze.after.source===t.sender.source.length&&t.freeze.after.encoded===t.sender.encoded.length&&t.freeze.after.packets===t.sender.packets.length&&(!t.transform||(t.barrier?.sealed===true&&t.barrier.failed===0&&t.barrier.received===t.barrier.emitted&&t.barrier.emitted===t.rows.filter(r=>r.digest).length&&!t.rows.some(r=>r.error||r.late)));
 const complete=trials.length===30&&trials.every(t=>t.sender&&t.stats&&t.sender.negotiation?.length===3&&captureOK(t))
 const media=t=>t.sender?.source?.length>0&&t.stats?.some(s=>s.type==='inbound-rtp'&&s.packetsReceived>0)
 const summary=Object.fromEntries(['baseline','lifecycle','encoder-only','rtp-only','full'].flatMap(mode=>[false,true].map(transform=>[mode+':'+transform,{total:trials.filter(t=>t.mode===mode&&t.transform===transform).length,media:trials.filter(t=>t.mode===mode&&t.transform===transform&&media(t)).length}])))
 const full=trials.filter(t=>t.mode==='full'&&t.transform),rtpOnly=trials.filter(t=>t.mode==='rtp-only'&&t.transform);const identity=full.length===3&&rtpOnly.length===3&&[...full,...rtpOnly].every(t=>t.matches?.length>=10&&t.matches.every(m=>m.candidates===1));
 writeFileSync('native-sender-activation.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,complete,identity,summary,promotionEligible:false,trials},null,2));
 if(!complete||!trials.every(media)||!identity)process.exitCode=1
}finally{await browser.close()}
