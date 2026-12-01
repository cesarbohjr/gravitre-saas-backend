import {chromium} from 'playwright';
import {writeFileSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
const profile=process.env.PROFILE??'clean',proofMode=process.env.PROOF_MODE??'poll',clockMode=process.env.CLOCK_MODE??'continuous',recovery=process.env.RECOVERY??'serialized',trials=[];
const browser=await chromium.launch({args:['--autoplay-policy=no-user-gesture-required']});
try{
 for(let repeat=1;repeat<=6;repeat++){
  const seed=41000+repeat;
  const args={delay:['delay','200ms'],jitter:['delay','100ms','50ms'],loss:['loss','3%'],combined:['delay','100ms','30ms','loss','3%','rate','1024kbit']}[profile];
  const tc=(...a)=>execFileSync('sudo',['tc',...a],{encoding:'utf8'});
  const seeded=process.env.SEED_NETEM==='1';
  if(seeded&&args){tc('qdisc','del','dev','lo','root');tc('qdisc','replace','dev','lo','root','netem',...args,'seed',String(seed));}
  const qdiscBefore=seeded?tc('-s','qdisc','show','dev','lo'):null;
  const proofOrdered=process.env.PROOF_ORDERED!=='0';
  const page=await browser.newPage();
  try{
   await page.goto('http://127.0.0.1:8797/');
   const result=await page.evaluate(async({proofMode,clockMode,recovery,profile,repeat,proofOrdered})=>{
    const {LiveReceiver}=await import('/live-module/live-epoch-receiver.mjs');
    const scheduled=[]; // No synthetic ingress impairment; native RTP and SCTP traverse tc netem.
    const session=crypto.randomUUID().replaceAll('-',''),wait=ms=>new Promise(r=>setTimeout(r,ms));
    const errors=[],rows=[],worklet=[],windows=[],probes=[],stats=[],control=[];let pc,worker,ctx,gate,receiver,capability,freeze,sender,cursor=0,done=false,poller,clock,proofBytes=0,requests=0,cutFrame=null,cutAt=null,pushBytes=0,pushMessages=0,channel=null,readyAck=false;
    const headers=()=>({'x-capability':capability});
    const api=async(path,opts={})=>{const res=await fetch(path,{...opts,headers:{...headers(),...opts.headers},signal:AbortSignal.timeout(8000)});if(!res.ok)throw Error(path+' '+res.status);return res.json()};
    const acceptProof=(p,s)=>receiver.handoff?receiver.stageProof(p,s):receiver.proof(p,s);
    const acceptMedia=(p,s)=>receiver.handoff?receiver.stageMedia(p,s):receiver.media(p,s);
    const poll=async()=>{while(!done){try{const res=await fetch('/live-proofs/'+session+'?after='+cursor,{headers:headers(),signal:AbortSignal.timeout(3000)});if(!res.ok)throw Error('proof fetch '+res.status);const body=await res.text();proofBytes+=new TextEncoder().encode(body).length;requests++;const data=JSON.parse(body);if(data.session!==session||data.after!==cursor||data.next!==cursor+data.packets.length||data.packets.length>32)throw Error('proof cursor');cursor=data.next;for(const p of data.packets)acceptProof(p,data.session)}catch(e){errors.push(String(e));break}await wait(20)}};
    try{
     const config={codec:'opus',sampleRate:48000,numberOfChannels:2};
     if(!(await AudioDecoder.isConfigSupported(config)).supported)throw Error('Opus unsupported');
     ctx=new AudioContext({sampleRate:48000});if(ctx.sampleRate!==48000)throw Error('sample rate');
     await ctx.audioWorklet.addModule('/live-module/live-authority-credit-gate.js');await ctx.audioWorklet.addModule('/live-module/reference-measurement-worklet.js');
     gate=new AudioWorkletNode(ctx,'authority-gate',{numberOfInputs:0,numberOfOutputs:1,outputChannelCount:[1]});const meter=new AudioWorkletNode(ctx,'reference-measurement',{numberOfInputs:1,numberOfOutputs:1,outputChannelCount:[1]});
     gate.port.onmessage=e=>{worklet.push(e.data);receiver?.rendered(e.data)};meter.port.onmessage=e=>windows.push(e.data);gate.connect(ctx.destination);gate.connect(meter);meter.connect(ctx.destination);await ctx.resume();
     receiver=new LiveReceiver({session,clockMode,recovery,port:gate.port,makeDecoder:(output,error)=>{const d=new AudioDecoder({output,error});d.configure(config);return d}});
     pc=new RTCPeerConnection({iceServers:[]});if(proofMode==='push'){channel=pc.createDataChannel('epoch-proof',{ordered:proofOrdered});channel.onmessage=e=>{try{pushBytes+=new TextEncoder().encode(e.data).length;pushMessages++;const value=JSON.parse(e.data);if(value[0]==='ready-ack'){if(value[1]!==session||readyAck)throw Error('invalid ready ack');readyAck=true;return}const [s,ssrc,timestamp,sequence,generation,index,source_pts,digest]=value;const p={ssrc,timestamp,sequence,generation,digest,provenance:{generation,epoch:generation,index,source_pts,encoder_pts:index*960,digest}};if(s!==session)throw Error('foreign proof channel');acceptProof(p,s)}catch(x){errors.push(String(x))}}}worker=new Worker('/identity-worker.js');worker.onerror=e=>errors.push(e.message);
     worker.onmessage=e=>{const r=e.data;rows.push(r);if(r.error)errors.push(r.error);if(r.digest)acceptMedia(r,session)};
     const tr=pc.addTransceiver('audio',{direction:'recvonly'});tr.setCodecPreferences(RTCRtpReceiver.getCapabilities('audio').codecs.filter(c=>c.mimeType.toLowerCase()==='audio/opus'));tr.receiver.transform=new RTCRtpScriptTransform(worker,{capturePayload:true});
     // No media element, MediaStreamAudioSourceNode, or native audible path.
     await pc.setLocalDescription(await pc.createOffer());for(let i=0;i<200&&pc.iceGatheringState!=='complete';i++)await wait(20);if(pc.iceGatheringState!=='complete')throw Error('ICE gathering');
     const offer=await api('/offer',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({session,proofMode,mode:'full',sdp:pc.localDescription.sdp,type:pc.localDescription.type})});
     capability=offer.capability;receiver.begin(1);await pc.setRemoteDescription({sdp:offer.sdp,type:offer.type});
     if(proofMode==='poll'){poller=poll();const ready=await api('/ready/'+session,{method:'POST'});if(!ready.ready||ready.session!==session)throw Error('invalid poll readiness');readyAck=true}else{for(let i=0;i<400&&channel.readyState!=='open';i++)await wait(20);if(channel.readyState!=='open')throw Error('proof channel not open');channel.send(JSON.stringify(['ready',session,capability]));for(let i=0;i<400&&!readyAck;i++)await wait(20);if(!readyAck)throw Error('readiness ack timeout')}control.push({type:'ready',at:performance.now()});clock=setInterval(()=>receiver.tick(),5);
     for(let i=0;i<300&&!windows.some(w=>w.oldEnergy>.025);i++)await wait(20);
     if(!windows.some(w=>w.oldEnergy>.025))throw Error('initial audio unavailable');
     await wait(300);
     // Do not claim cancellation from an already silent path. The original
     // tone must occupy a recent full observation window at request time.
     for(let i=0;i<150&&!windows.some(w=>w.oldEnergy>.025&&w.endFrameExclusive<=Math.round(ctx.currentTime*48000)&&w.endFrameExclusive>Math.round(ctx.currentTime*48000)-960);i++)await wait(10);
     const old=receiver.trace.find(e=>e.type==='decode');const sample=rows.find(r=>r.digest);
     cutFrame=Math.round(ctx.currentTime*48000);cutAt=performance.now();receiver.cut();control.push({type:'local-cut',frame:cutFrame,at:cutAt});
     const fake=(g)=>({ssrc:sample.ssrc,timestamp:sample.timestamp,digest:sample.digest,sequence:sample.sequence,generation:g,provenance:{generation:g,epoch:g,index:0,source_pts:0,encoder_pts:0,digest:sample.digest}});
     probes.push({kind:'stale',accepted:receiver.proof(fake(1),session)},{kind:'future',accepted:receiver.proof(fake(2),session)},{kind:'foreign',accepted:receiver.proof(fake(2),'foreign')});
     receiver.armHandoff(2);const cut=await api('/cut/'+session+'?defer=true',{method:'POST'});if(cut.generation!==2||cut.deferred!==true)throw Error('cut generation');receiver.begin(2);control.push({type:'begin',frame:Math.round(ctx.currentTime*48000),at:performance.now()});
     if(proofMode==='push'){channel.send(JSON.stringify(['activate',session,capability,2]));}
     else{const activation=await api('/activate/'+session+'/2',{method:'POST'});if(!activation.activated||activation.generation!==2)throw Error('activation acknowledgement');}
     control.push({type:'activation-request',at:performance.now()});
     const end=performance.now()+2000;
     while(performance.now()<end){if(!probes.some(p=>p.kind==='duplicate')&&receiver.lastProof?.generation===2){const p=receiver.lastProof;probes.push({kind:'duplicate',accepted:receiver.proof(p,session)})}await wait(10)}
    }catch(e){errors.push(String(e))}finally{
     if(capability){try{freeze=await api('/freeze/'+session,{method:'POST'});await wait(500)}catch(e){errors.push(String(e))}}
     done=true;await poller;clearInterval(clock);receiver?.abortHandoff();
     if(pc){for(const s of (await pc.getStats()).values())stats.push({...s});pc.close()}
     worker?.terminate();
     if(receiver?.active){receiver.cut();await wait(50)}
     if(capability){try{sender=await api('/evidence/'+session)}catch(e){errors.push(String(e))}}
     await ctx?.close()
    }
    const cutEvent=worklet.find(e=>e.type==='cut'&&e.generation===1),begin=worklet.find(e=>e.type==='begin'&&e.generation===2);
    const quiet=windows.find(w=>cutEvent&&w.startFrame>=cutEvent.frame&&w.peak<1e-5);
    const replacement=windows.find(w=>begin&&w.startFrame>=begin.frame&&w.newEnergy>.025);
    const cessation=worklet.find(e=>e.type==='cessation'&&e.generation===1),first=worklet.find(e=>e.type==='first-sample'&&e.generation===2);
    const stale=windows.filter(w=>cutEvent&&w.startFrame>=cutEvent.frame&&w.oldEnergy>.025);
    const post=windows.filter(w=>replacement&&w.startFrame>=replacement.startFrame&&w.endFrameExclusive<=replacement.startFrame+48000);
    let maxGap=0,gap=0;for(const w of post){gap=w.newEnergy>.025?0:gap+10;maxGap=Math.max(maxGap,gap)}
    return {session,recovery,scheduled,errors,rows,worklet,windows,probes,stats,control,freeze,sender,trace:receiver?.trace??[],receiverErrors:receiver?.errors??[],peak:receiver?.peak,proofMode,clockMode,readyAck,proofBytes,requests,pushBytes,pushMessages,metrics:{lastOriginalFrame:cessation?.lastRenderedFrame??null,firstReplacementFrame:first?.frame??null,requestToCessationMs:cessation&&cessation.lastRenderedFrame>=0&&cutFrame!==null?Math.max(0,(cessation.lastRenderedFrame+1-cutFrame)/48):null,cutToCessationMs:cessation&&cessation.lastRenderedFrame>=0?Math.max(0,(cessation.lastRenderedFrame+1-cessation.frame)/48):null,sampleGapMs:cessation&&first?(first.frame-cessation.lastRenderedFrame-1)/48:null,requestToFirstSampleMs:first&&cutFrame!==null?(first.frame-cutFrame)/48:null,precutActive:cutFrame!==null&&windows.some(w=>w.oldEnergy>.025&&w.endFrameExclusive<=cutFrame&&w.endFrameExclusive>cutFrame-960),requestToSilenceMs:quiet&&cutFrame!==null?(quiet.startFrame-cutFrame)/48:null,requestToReplacementMs:replacement&&cutFrame!==null?(replacement.startFrame-cutFrame)/48:null,maxGapMs:post.length>=90?maxGap:null,staleWindows:stale.length,replacementWindows:post.filter(w=>w.newEnergy>.025).length}}
   },{proofMode,clockMode,recovery,profile,repeat,proofOrdered});
   const sent=(result.sender?.packets??[]).filter(p=>p.generation===2);
   const keys=new Set(sent.map(p=>p.provenance.index+':'+p.digest));
   const pcm=new Map((result.trace??[]).filter(e=>e.type==='pcm'&&e.g===2).map(e=>[e.seq,e.index+':'+e.digest]));
   const rendered=(result.worklet??[]).filter(e=>e.type==='rendered'&&e.generation===2&&!e.concealed);
   const authentic=new Set(rendered.map(e=>pcm.get(e.seq)).filter(k=>keys.has(k)));
   const coverage={sent:sent.length,authentic:authentic.size,ratio:sent.length?authentic.size/sent.length:null,exact:keys.size===sent.length&&authentic.size===rendered.length};
   trials.push({repeat,...result,coverage,proofOrdered,netemSeed:seeded&&args?seed:null,qdiscBefore,qdiscAfter:seeded?tc('-s','qdisc','show','dev','lo'):null})
  }catch(e){trials.push({repeat,proofOrdered,netemSeed:seeded&&args?seed:null,errors:[String(e)]})}finally{await page.close();writeFileSync('live-network-recovery.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,profile,proofMode,clockMode,recovery,impairment:'native-loopback-netem',promotionEligible:false,trials},null,2))}
 }
 const coverageFloor=profile==='clean'||profile==='delay'?0.99:0.90;
 const aggregateFloor=profile==='jitter'?0.95:coverageFloor;
 const sentTotal=trials.reduce((n,t)=>n+(t.coverage?.sent??0),0),authenticTotal=trials.reduce((n,t)=>n+(t.coverage?.authentic??0),0);
 const coveragePassed=sentTotal>0&&authenticTotal/sentTotal>=aggregateFloor&&trials.every(t=>t.coverage?.exact===true&&t.coverage.ratio>=coverageFloor);
 const passed=coveragePassed&&trials.length===6&&trials.every(t=>!t.errors.length&&!t.receiverErrors?.length&&t.freeze?.senderStopped&&t.probes?.length===4&&t.probes.every(p=>!p.accepted)&&t.metrics?.precutActive===true&&t.metrics?.staleWindows===0&&!t.worklet.some(e=>e.type==='reject')&&!t.sender?.errors?.length&&t.readyAck===true&&t.sender?.readiness?.length===1&&t.sender.readiness[0].sourceCount===0&&t.sender?.activationEvents?.length===1&&t.sender.activationEvents[0].generation===2&&t.sender.source.slice(0,t.sender.activationEvents[0].sourceCount).every(s=>s.generation===1)&&t.sender.source.slice(t.sender.activationEvents[0].sourceCount).every(s=>s.generation===2)&&Number.isFinite(t.metrics.requestToCessationMs)&&t.metrics.requestToCessationMs<=300&&t.metrics.cutToCessationMs===0&&Number.isFinite(t.metrics.requestToFirstSampleMs)&&Number.isFinite(t.metrics.requestToReplacementMs)&&Number.isFinite(t.metrics.maxGapMs)&&t.metrics.maxGapMs<=100&&t.peak<=32);
 writeFileSync('live-network-recovery.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,profile,proofMode,clockMode,recovery,impairment:'native-loopback-netem',passed,promotionEligible:false,coveragePassed,coverageFloor,aggregateFloor,sentTotal,authenticTotal,trials},null,2));if(!passed)process.exitCode=1
}finally{await browser.close()}
