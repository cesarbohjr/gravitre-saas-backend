import {chromium} from 'playwright'
import {writeFileSync} from 'node:fs'
const browser=await chromium.launch({args:['--autoplay-policy=no-user-gesture-required']})
const trials=[]
try{
 for(let repeat=1;repeat<=6;repeat++){
  const page=await browser.newPage()
  try{
   await page.goto('http://127.0.0.1:8797/')
   const result=await page.evaluate(async()=>{
    if(!('RTCRtpScriptTransform' in window))throw Error('encoded transform unsupported')
    const session=crypto.randomUUID(),pc=new RTCPeerConnection(),worker=new Worker('/identity-worker.js'),rows=[],wait=ms=>new Promise(r=>setTimeout(r,ms))
    worker.onmessage=e=>rows.push(e.data)
    const transceiver=pc.addTransceiver('audio',{direction:'recvonly'})
    transceiver.receiver.transform=new RTCRtpScriptTransform(worker)
    const audio=document.createElement('audio');audio.autoplay=true;document.body.append(audio)
    pc.ontrack=e=>{audio.srcObject=new MediaStream([e.track]);audio.play().catch(()=>{})}
    try{
     await pc.setLocalDescription(await pc.createOffer())
     for(let i=0;i<200&&pc.iceGatheringState!=='complete';i++)await wait(20)
     if(pc.iceGatheringState!=='complete')throw Error('ICE gather timeout')
     const response=await fetch('/offer',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({session,sdp:pc.localDescription.sdp,type:pc.localDescription.type})})
     if(!response.ok)throw Error('offer '+response.status)
     await pc.setRemoteDescription(await response.json())
     for(let i=0;i<200&&rows.filter(r=>r.digest).length<10;i++)await wait(20)
     if(rows.filter(r=>r.digest).length<10)throw Error('encoded audio unavailable')
     await fetch('/cut/'+session,{method:'POST'});await wait(450)
     await fetch('/cut/'+session,{method:'POST'});await wait(450)
     const sender=await(await fetch('/evidence/'+session)).json()
     return {rows,sender}
    }finally{pc.close();worker.terminate();audio.remove()}
   })
   const matches=result.rows.filter(r=>r.digest).map(r=>{
    const candidates=result.sender.packets.filter(p=>p.ssrc===r.ssrc&&p.timestamp===r.timestamp&&p.digest===r.digest&&(r.sequence===null||p.sequence===r.sequence))
    return {receiver:r,candidates:candidates.length,generation:candidates.length===1?candidates[0].generation:null}
   })
   trials.push({repeat,...result,matches,transportIdentityMatched:matches.filter(m=>m.candidates===1).length,generationProvenanceEstablished:matches.filter(m=>m.candidates===1&&m.generation!==null).length})
  }catch(e){trials.push({repeat,error:String(e)})}finally{await page.close()}
 }
 const complete=trials.length===6&&trials.every(t=>!t.error&&t.matches?.length>=10&&!t.sender.errors.length&&t.sender.cuts.length===2)
 const identityFeasible=complete&&trials.every(t=>t.matches.every(m=>m.candidates===1))
 writeFileSync('native-rtp-identity.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,complete,identityFeasible,generationFeasible:false,promotionEligible:false,trials},null,2))
 if(!identityFeasible)process.exitCode=1
}finally{await browser.close()}
