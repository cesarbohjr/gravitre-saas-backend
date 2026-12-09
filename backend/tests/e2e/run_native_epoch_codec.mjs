import {chromium} from 'playwright'
import {writeFileSync} from 'node:fs'
const browser=await chromium.launch({args:['--autoplay-policy=no-user-gesture-required']})
const trials=[]
try{
 for(let repeat=1;repeat<=6;repeat++)for(const mode of ['full'])for(const transform of [true]){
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
    const transceiver=pc.addTransceiver('audio',{direction:'recvonly'});const opus=RTCRtpReceiver.getCapabilities('audio').codecs.filter(c=>c.mimeType.toLowerCase()==='audio/opus');if(!opus.length)throw Error('Opus unavailable');transceiver.setCodecPreferences(opus)
    if(worker)transceiver.receiver.transform=new RTCRtpScriptTransform(worker,{capturePayload:true})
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
   let decoderReplay=null;
   if(result.sender?.cuts?.length===2&&matches.length&&matches.every(m=>m.candidates===1&&m.generation!==null)){
    decoderReplay=await page.evaluate(async({rows,packets,cuts,session})=>{
     const config={codec:'opus',sampleRate:48000,numberOfChannels:2};
     if(!('AudioDecoder' in window)||!(await AudioDecoder.isConfigSupported(config)).supported)throw Error('WebCodecs Opus unavailable');
     const events=[],errors=[],outputs=[],pending=[];let active=0,retired=0,next=0,decoder=null,epoch=0;
     const digest=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
     const begin=g=>{if(decoder||g!==retired+1)throw Error('unauthorized begin');active=g;next=0;const e=++epoch;decoder=new AudioDecoder({output:d=>{try{if(active!==g||epoch!==e){errors.push('retired decoder output');return}const data=new Float32Array(d.numberOfFrames*d.numberOfChannels);for(let ch=0;ch<d.numberOfChannels;ch++)d.copyTo(data.subarray(ch*d.numberOfFrames,(ch+1)*d.numberOfFrames),{planeIndex:ch,format:'f32-planar'});const row={g,epoch:e,timestamp:d.timestamp,frames:d.numberOfFrames,rate:d.sampleRate};outputs.push(row);pending.push(digest(data.buffer).then(h=>row.digest=h))}catch(x){errors.push(String(x))}finally{d.close()}},error:e=>errors.push(String(e))});decoder.configure(config);events.push({type:'begin',g,epoch:e})};
     const cut=g=>{if(active!==g||!decoder)throw Error('invalid cut');active=0;retired=g;decoder.reset();decoder.close();decoder=null;events.push({type:'cut',g})};
     const admit=async(item,claimedSession=session)=>{const p=item?.proof,b=item?.row;if(claimedSession!==session||!decoder||!p||p.generation!==active||p.epoch!==active||p.index!==next||!b?.payload){events.push({type:'reject',g:p?.generation,index:p?.index});return false}const bytes=Uint8Array.from(b.payload);if(await digest(bytes)!==p.digest)throw Error('payload digest mismatch');decoder.decode(new EncodedAudioChunk({type:'key',timestamp:(p.source_pts/960)*20000,duration:20000,data:bytes}));next++;events.push({type:'admit',g:active,index:p.index});return true};
     const items=rows.filter(r=>r.digest).map(row=>({row,proof:packets.find(p=>p.ssrc===row.ssrc&&p.timestamp===row.timestamp&&p.digest===row.digest&&(row.sequence===null||row.sequence===p.sequence))?.provenance}));
     if(cuts.map(c=>c.retired).join(',')!=='1,2')throw Error('invalid control record');
     try{for(let g=1;g<=3;g++){const group=items.filter(i=>i.proof?.generation===g);if(!group.length)throw Error('missing generation');if(g>1){if(await admit(group[0]))throw Error('future accepted')}begin(g);if(g>1&&await admit(items.find(i=>i.proof?.generation===g-1)))throw Error('stale accepted');if(await admit(group[0],'foreign'))throw Error('foreign accepted');for(const item of group)if(!await admit(item))throw Error('valid packet rejected');if(await admit(group[0]))throw Error('duplicate accepted');await decoder.flush();await Promise.all(pending);cut(g)}return {events,outputs,errors,passed:errors.length===0&&outputs.length===items.length&&outputs.every(d=>d.frames===960&&d.rate===48000)}}finally{if(decoder&&decoder.state!=='closed')decoder.close()}
    },{rows:result.rows,packets:result.sender.packets,cuts:result.sender.cuts,session:result.session}).catch(e=>({passed:false,error:String(e)}))
   }
   trials.push({repeat,mode,transform,...result,browserErrors,matches,decoderReplay,transportIdentityMatched:matches.filter(m=>m.candidates===1).length,generationProvenanceEstablished:matches.filter(m=>m.candidates===1&&m.generation!==null).length})
  }catch(e){trials.push({repeat,mode,transform,error:String(e),browserErrors})}finally{await page?.close();writeFileSync('native-epoch-codec.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,complete:false,promotionEligible:false,trials},null,2))}
 }
 const captureOK=t=>!t.error&&!t.errors?.length&&t.freeze?.senderStopped===true&&t.sender?.freeze?.senderStopped===true&&t.freeze.after.source===t.sender.source.length&&t.freeze.after.encoded===t.sender.encoded.length&&t.freeze.after.packets===t.sender.packets.length&&(!t.transform||(t.barrier?.sealed===true&&t.barrier.failed===0&&t.barrier.received===t.barrier.emitted&&t.barrier.emitted===t.rows.filter(r=>r.digest).length&&!t.rows.some(r=>r.error||r.late)));
 const complete=trials.length===6&&trials.every(t=>t.sender&&t.stats&&t.sender.negotiation?.length===3&&captureOK(t))
 const media=t=>t.sender?.source?.length>0&&t.stats?.some(s=>s.type==='inbound-rtp'&&s.packetsReceived>0)
 const identity=complete&&trials.every(t=>t.matches?.length>=10&&t.matches.every(m=>m.candidates===1&&m.generation!==null)&&t.sender.errors.length===0&&t.sender.packets.length===t.matches.length&&t.sender.packets.every((p,i)=>p.provenance&&p.encoderMatchCount===1&&p.provenance.source_pts===i*960&&((p.timestamp-p.provenance.source_pts)>>>0)===t.sender.rtpOrigin));
 const replay=identity&&trials.every(t=>t.decoderReplay?.passed===true);
 writeFileSync('native-epoch-codec.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,complete,identity,replay,promotionEligible:false,scope:'native preencoded RTP, offline browser decoder replay; no live playback authority',trials},null,2));
 if(!complete||!trials.every(media)||!identity||!replay)process.exitCode=1
}finally{await browser.close()}
