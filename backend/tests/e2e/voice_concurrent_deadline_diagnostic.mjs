import {chromium} from 'playwright'
import {readFileSync,writeFileSync} from 'node:fs'
import {modes} from './reference-codec-contract.mjs'
const source=readFileSync(new URL('./reference-codec-contract.mjs',import.meta.url),'utf8'),base=readFileSync(new URL('./reference-media-identity.mjs',import.meta.url),'utf8')
const lifecycle=readFileSync(new URL('./reference-opus-lifecycle.mjs',import.meta.url),'utf8')
const identity=readFileSync(new URL('./opus_decoder_identity.mjs',import.meta.url),'utf8')
const diagnostics=readFileSync(new URL('./reference-codec-diagnostics.mjs',import.meta.url),'utf8')
const holdingSource=readFileSync(new URL('./reference-preauth-holding.mjs',import.meta.url),'utf8')
const recoverySource=readFileSync(new URL('./reference-cursor-recovery.mjs',import.meta.url),'utf8')
const concurrentSource=readFileSync(new URL('./reference-concurrent-deadline.mjs',import.meta.url),'utf8')
const browser=await chromium.launch({args:['--autoplay-policy=no-user-gesture-required']})
const trials=[]
try{
 for(let repeat=1;repeat<=3;repeat++)for(const mode of modes.filter(m=>m.codec==='opus'))for(const fence of [true])for(const scenario of ['audible'])for(const arm of (repeat%2?['holding','recovery','concurrent']:['concurrent','recovery','holding'])){
 const page=await browser.newPage()
 try{
 await page.goto('http://127.0.0.1:8797/')
 const result=await page.evaluate(async({source,base,diagnostics,lifecycle,identity,mode,fence,scenario,arm,holdingSource,recoverySource,concurrentSource})=>{
 const {DecoderIdentity}=await import(URL.createObjectURL(new Blob([identity],{type:'text/javascript'})))
 const {OpusOutputLedger,generationAccounting}=await import(URL.createObjectURL(new Blob([lifecycle],{type:'text/javascript'})))
 const {summarizePackets,selectRTCStats}=await import(URL.createObjectURL(new Blob([diagnostics],{type:'text/javascript'})))
 const {wrap,unwrap,GenerationInbox,DecodeFence,mediaOptions}=await import(URL.createObjectURL(new Blob([source],{type:'text/javascript'})))
 const {boundedSend,paceMedia,generationSlot}=await import(URL.createObjectURL(new Blob([base],{type:'text/javascript'})))
 const wait=ms=>new Promise(r=>setTimeout(r,ms)),until=async(fn)=>{for(let i=0;i<1000&&!fn();i++)await wait(10);if(!fn())throw Error('timeout')}
 const {cursorRecoveryClass}=await import(URL.createObjectURL(new Blob([recoverySource],{type:'text/javascript'})))
 const {concurrentDeadlineClass}=await import(URL.createObjectURL(new Blob([concurrentSource],{type:'text/javascript'})))
 const Inbox=arm==='concurrent'?concurrentDeadlineClass(GenerationInbox):arm==='recovery'?cursorRecoveryClass(GenerationInbox):GenerationInbox
 const a=new RTCPeerConnection(),b=new RTCPeerConnection(),ctl=a.createDataChannel('control',{ordered:true}),media=a.createDataChannel('media',mediaOptions(mode)),session=crypto.randomUUID().replaceAll('-',''),inbox=new Inbox(session,mode.codec)
 const {PreauthHolding}=await import(URL.createObjectURL(new Blob([holdingSource],{type:'text/javascript'})))
 const holding=new PreauthHolding(inbox,{enabled:true})
 const ctx=new AudioContext({sampleRate:48000});await ctx.resume();await ctx.audioWorklet.addModule('/reference-worklet.js')
 const bus=ctx.createGain(),tap=new AudioWorkletNode(ctx,'reference-measurement'),silent=ctx.createGain(),rendered=[];silent.gain.value=0;bus.connect(ctx.destination);bus.connect(tap).connect(silent).connect(ctx.destination);tap.port.onmessage=e=>rendered.push(e.data)
 let fault=null,ack=0,active=1,next=0,cutAt=null,firstAt=null,accepted=0,missing=0,stale=0,oldAfterCut=0,maxBuffered=0,maxHorizon=0,payloadBytes=0,oldEnd=0,processing=false
 const nodes=new Set(),trace=[],arrivalTrace=[],transportStats=[],playedTrace=[],missingTrace=[],codecTrace=[],decoderTrace=[],nodeTrace=[],cutTrace=[],controlTrace=[],probes=[]
 const snapshot=async(label)=>{try{transportStats.push({label,at:performance.now(),sender:selectRTCStats(await a.getStats()),receiver:selectRTCStats(await b.getStats())})}catch(e){transportStats.push({label,error:String(e)})}}
 const evidence=()=>({trace,arrivalTrace,transportStats,timing:summarizePackets(trace,arrivalTrace),payloadBytes,codecTrace,decoderTrace,holdingTrace:holding.events,recoveryTrace:inbox.recoveryTrace??[],expiredTrace:inbox.expiredTrace??[],maxDeadlineCount:inbox.maxDeadlineCount??0,maxSharedOccupancy:holding.maxOccupancy,rendered:[...rendered],playedTrace,nodeTrace,cutTrace,controlTrace,probes,firstAt,cutAt,oldEnd,oldAfterCut,generationAccounting:generationAccounting(arrivalTrace,playedTrace,missingTrace,{1:13,2:100})})
 const config={codec:'opus',sampleRate:48000,numberOfChannels:1}
 const decoder=new DecodeFence(inbox,()=>{
 if(mode.codec==='pcm')return {close(){},async decode(p){const v=new DataView(p.payload.buffer,p.payload.byteOffset,p.payload.byteLength);return Float32Array.from({length:960},(_,i)=>v.getInt16(i*2,true)/32768)}}
 // The inbox authorizes ordered packets and explicit deadline losses.
 // Keep codec state within an epoch; never flush individual packets.
 const own=inbox.epoch,g=inbox.generation,ledger=new DecoderIdentity(own,{streaming:true,allowGaps:true})
 let pending=null,closed=false,failure=null
 const fail=e=>{failure=e;if(pending){const q=pending;pending=null;clearTimeout(q.timer);q.reject(e)}}
 const d=new AudioDecoder({output:data=>{const q=pending,expected=q?q.timestamp:null,row={g,epoch:own,currentEpoch:inbox.epoch,seq:q?.p.seq??null,networkTimestamp:q?q.p.seq*20000:null,expectedTimestamp:expected,actualTimestamp:data.timestamp,residualUs:expected===null?null:data.timestamp-expected,duration:data.duration,frames:data.numberOfFrames,accepted:false,callbackMs:performance.now()};decoderTrace.push(row)
 try{if(closed||!inbox.current(own))return;if(!ledger.output(own,data.timestamp,data.numberOfFrames,data.duration)||!q)throw Error('unexpected decoder output');const out=new Float32Array(data.numberOfFrames);data.copyTo(out,{planeIndex:0,format:'f32-planar'});let sum=0,peak=0;for(const v of out){sum+=v*v;peak=Math.max(peak,Math.abs(v))}row.rms=Math.sqrt(sum/out.length);row.peak=peak;row.accepted=true;pending=null;clearTimeout(q.timer);q.resolve(out)}catch(e){row.error=String(e);fail(e);if(inbox.current(own))fault=String(e)}finally{data.close()}},error:e=>{if(!closed&&inbox.current(own)){fail(e);fault=String(e)}}});d.configure(config)
 return {close(){closed=true;ledger.retire();fail(Error('retired decoder'));if(d.state!=='closed')d.close()},decode(p){return new Promise((resolve,reject)=>{if(closed||failure||!inbox.current(own)||p.generation!==g){reject(failure||Error('retired decoder'));return}try{const timestamp=ledger.submit(p.seq);pending={p,timestamp,resolve,reject,timer:setTimeout(()=>fail(Error('decoder output timeout')),2000)};d.decode(new EncodedAudioChunk({type:'key',timestamp,duration:20000,data:p.payload}))}catch(e){fail(e);reject(e)}})}}
 })
 const stop=()=>{cutTrace.push({atMs:ctx.currentTime*1000,wallMs:performance.now(),generation:inbox.generation,epoch:inbox.epoch,nodeCount:nodes.size,nextMs:next*1000});holding.clear(performance.now());inbox.cut();decoder.retire();for(const n of nodes){try{n.stop()}catch{}}nodes.clear();next=ctx.currentTime}
 const drain=async()=>{if(processing)return;processing=true;try{holding.expire(performance.now());let skipped=0;for(;;){if(!inbox.current(inbox.epoch))break;if(inbox.pending.size&&generationSlot(ctx.currentTime,next,fence&&inbox.generation===2&&inbox.next===0)===null)break;const item=inbox.take(performance.now());if(!item)break;if(item.kind==='missing'){missing++;missingTrace.push({g:inbox.generation,seq:item.seq});if(++skipped>=8)break;continue}const p=item.packet,decodeStart=performance.now(),samples=await decoder.decode(item);const row=arrivalTrace.find(x=>x.g===p.generation&&x.seq===p.seq&&x.accepted);if(row)row.decodeMs=performance.now()-decodeStart;if(!samples||!inbox.current(item.epoch))continue;if(samples.length!==960)throw Error('unexpected decoded frame length')
 const at=generationSlot(ctx.currentTime,next,fence&&p.generation===2&&p.seq===0);if(at===null){stop();throw Error('playback horizon exceeded')}const buf=ctx.createBuffer(1,960,48000);buf.copyToChannel(samples,0);const node=ctx.createBufferSource();node.buffer=buf;node.connect(bus);next=at+.02;maxHorizon=Math.max(maxHorizon,next-ctx.currentTime);nodes.add(node);const record={g:p.generation,seq:p.seq,epoch:item.epoch,scheduledAtMs:ctx.currentTime*1000,startMs:at*1000,endMs:(at+.02)*1000,wallMs:performance.now()};nodeTrace.push(record);node.onended=()=>{record.endedCallbackMs=ctx.currentTime*1000;nodes.delete(node)};node.start(at);playedTrace.push({g:p.generation,seq:p.seq,scheduledMs:at*1000});if(p.generation===1){oldEnd=next;if(cutAt!==null)oldAfterCut++}else accepted++
 }}catch(e){fault=String(e);stop()}finally{processing=false}}
 const timer=setInterval(()=>void drain(),5)
 a.onicecandidate=e=>{if(e.candidate)b.addIceCandidate(e.candidate).catch(()=>{})};b.onicecandidate=e=>{if(e.candidate)a.addIceCandidate(e.candidate).catch(()=>{})}
 ctl.onmessage=e=>{const m=JSON.parse(e.data);if(m.session===session&&m.type==='ack'){ack=m.generation;controlTrace.push({type:'ack',g:ack,atMs:ctx.currentTime*1000,wallMs:performance.now()})}}
 const receiveMedia=(raw,channel)=>{const p=unwrap(raw),arrived=performance.now(),row={g:p?.generation,seq:p?.seq,arrived,accepted:false,bytes:raw.byteLength,channel,receiverGeneration:inbox.generation,epoch:inbox.epoch};inbox.observe?.(p,arrived);const expiredBefore=inbox.expiredTrace?.length??0;const ok=holding.accept(p,arrived,row,{allowHold:channel==='media'});if((inbox.expiredTrace?.length??0)>expiredBefore)row.reason='independent-deadline-expired';if(p?.generation===3)probes.push({g:p.generation,seq:p.seq,accepted:ok,receiverGeneration:inbox.generation,epoch:inbox.epoch});if(p)arrivalTrace.push(row);if(!ok){if(p&&p.generation<=inbox.retired)stale++;return}void drain()}
 b.ondatachannel=e=>{const ch=e.channel;ch.binaryType='arraybuffer';if(ch.label==='control')ch.onmessage=e=>{
 if(typeof e.data==='string'){let m;try{m=JSON.parse(e.data)}catch{return}if(m.session===session&&m.type==='begin'&&inbox.begin(m.generation)){decoder.retire();controlTrace.push({type:'begin-received',g:m.generation,atMs:ctx.currentTime*1000,wallMs:performance.now()});ch.send(JSON.stringify({type:'ack',session,generation:m.generation}))}return}
 // Explicit reliable control envelope: tag 0x42, followed by a validated media envelope.
 // Only control channel can establish authority, and only for the next generation.
 const bytes=new Uint8Array(e.data),raw=bytes.slice(1).buffer,p=unwrap(raw);if(bytes[0]===0x42&&p&&p.session===session&&p.codec===mode.codec&&p.seq===0&&inbox.begin(p.generation)){decoder.retire();controlTrace.push({type:'begin-received',g:p.generation,atMs:ctx.currentTime*1000,wallMs:performance.now(),initialMedia:true});receiveMedia(raw,'control-initial');holding.release(p.generation,performance.now());void drain();ch.send(JSON.stringify({type:'ack',session,generation:p.generation}))}
 };else ch.onmessage=e=>receiveMedia(e.data,'media')}
 let enc=null,ledger=null,flushPromise=null
 const retireEncoder=()=>{ledger?.retire();if(enc&&enc.state!=='closed')enc.close();enc=null;ledger=null;flushPromise=null}
 try{
 if(mode.codec==='opus'){if(typeof AudioEncoder==='undefined'||typeof AudioDecoder==='undefined')throw Error('WebCodecs unavailable');if(!(await AudioEncoder.isConfigSupported({...config,bitrate:48000})).supported||!(await AudioDecoder.isConfigSupported(config)).supported)throw Error('Opus unsupported')}
 await a.setLocalDescription(await a.createOffer());await b.setRemoteDescription(a.localDescription);await b.setLocalDescription(await b.createAnswer());await a.setRemoteDescription(b.localDescription);await until(()=>ctl.readyState==='open'&&media.readyState==='open')
 const samplesFor=(g,seq)=>Float32Array.from({length:960},(_,i)=>.1*Math.sin(2*Math.PI*(g===1?1100:1700)*(seq*960+i)/48000))
 const begin=async(g,waitAck=true,deferBegin=false)=>{retireEncoder();if(!deferBegin){controlTrace.push({type:'begin-sent',g,atMs:ctx.currentTime*1000,wallMs:performance.now()});ctl.send(JSON.stringify({type:'begin',session,generation:g}));if(waitAck)await until(()=>ack===g)}if(mode.codec==='opus'){
 const own=new OpusOutputLedger(g,g===1?13:100);ledger=own
 const inputTimes=new Map()
 enc=new AudioEncoder({output:c=>{if(own.closed)return;
 // Record the raw callback before validation so a rejected timestamp survives
 // in the artifact. Do not infer a sequence for malformed codec output.
 const row={g,timestamp:c.timestamp,duration:c.duration,bytes:c.byteLength,accepted:false,outputMs:performance.now(),submitted:own.submitted,next:own.next,flushing:own.flushing};codecTrace.push(row)
 try{const p=new Uint8Array(c.byteLength);c.copyTo(p);row.accepted=own.output(c.timestamp,c.duration,p);if(row.accepted){const seq=own.lastOutputSeq;row.seq=seq;row.timestampErrorUs=c.timestamp-(own.offset+seq*20000);row.encodeMs=inputTimes.has(seq)?performance.now()-inputTimes.get(seq):null}else{row.terminalPadding=true}}catch(e){row.error=String(e);own.error=String(e)}},error:e=>{if(!own.closed)own.error=String(e)}})
 enc.configure({...config,bitrate:48000,opus:{frameDuration:20000}})
 own.inputTimes=inputTimes
 }}
 const packet=async(g,seq)=>{let payload;if(mode.codec==='pcm'){const samples=samplesFor(g,seq);payload=new Uint8Array(1920);const v=new DataView(payload.buffer);samples.forEach((x,i)=>v.setInt16(i*2,Math.round(x*32768),true))}else{
 const own=ledger,encoder=enc;if(!own||own.generation!==g||own.closed||active!==g)throw Error('encoder generation retired')
 // Feed at most four frames ahead; no per-frame flush. Output callbacks may
 // produce zero or multiple packets. A final flush happens once per generation.
 while(own.submitted<Math.min(own.count,seq+4)){const i=own.submitted,timestamp=own.submit(i);own.inputTimes.set(i,performance.now());const data=new AudioData({format:'f32',sampleRate:48000,numberOfFrames:960,numberOfChannels:1,timestamp,data:samplesFor(g,i)});try{encoder.encode(data)}finally{data.close()}}
 if(own.submitted===own.count&&!flushPromise){own.beginFlush();flushPromise=encoder.flush().then(()=>own.finish()).catch(e=>{if(!own.closed)own.error=String(e)})}
 let record=null;const deadline=performance.now()+2000
 while(!record){if(own.closed||ledger!==own||active!==g)throw Error('encoder generation retired');if(own.error)throw Error(own.error);record=own.take(seq);if(record)break;if(performance.now()>=deadline)throw Error('encoder output timeout');await wait(1)}
 payload=record.payload
 if(seq===own.count-1){await flushPromise;if(own.error)throw Error(own.error)}
 }return wrap(session,g,seq,payload,mode.codec)}
 const send=async(g,seq,raw=null)=>{const encodeStart=performance.now(),bytes=raw??await packet(g,seq),started=performance.now(),encodeMs=raw===null?started-encodeStart:null;const ok=await boundedSend(media,bytes,()=>raw!==null||active===g,{limit:8192});maxBuffered=Math.max(maxBuffered,media.bufferedAmount);payloadBytes+=bytes.byteLength;trace.push({g,seq,encodeMs,waitMs:performance.now()-started,sentAt:performance.now(),bytes:bytes.byteLength,ok});if(!ok)throw Error('backpressure or cancellation');return true}
 await snapshot('connected');firstAt=ctx.currentTime;await begin(1);await paceMedia({count:12,allowed:()=>active===1,send:i=>send(1,i)});await until(()=>oldEnd>0);if(scenario==='audible')await until(()=>rendered.some(x=>x.oldEnergy>.015&&x.oldEnergy>2*x.newEnergy))
 const late=await packet(1,12);await snapshot('before-cut');cutAt=ctx.currentTime;if(fence)stop();active=2;retireEncoder();await send(1,12,late);await wait(30);await begin(2,arm==='ack',arm!=='ack');
 // Overlap sends only on the authenticated session; receiver still rejects any media before BEGIN.
 // No quarantine or implicit generation authorization. Any lost early packet counts as loss.
 if(arm!=='ack'){const start=performance.now(),raw=await packet(2,0),envelope=new Uint8Array(raw.byteLength+1);envelope[0]=0x42;envelope.set(new Uint8Array(raw),1);const ok=await boundedSend(ctl,envelope.buffer,()=>active===2,{limit:8192});if(!ok)throw Error('initial control send failed');maxBuffered=Math.max(maxBuffered,ctl.bufferedAmount);payloadBytes+=envelope.byteLength;trace.push({g:2,seq:0,ok,channel:'control-initial',sentAt:performance.now(),bytes:envelope.byteLength,encodeMs:performance.now()-start});controlTrace.push({type:'begin-sent',g:2,atMs:ctx.currentTime*1000,wallMs:performance.now(),initialMedia:true});await wait(20);await paceMedia({count:99,allowed:()=>active===2,send:i=>send(2,i+1)})}else await paceMedia({count:100,allowed:()=>active===2,send:i=>send(2,i)});await until(()=>ack===2);const probe=wrap(session,3,0,new Uint8Array([1]),mode.codec);await boundedSend(media,probe,()=>active===2,{limit:8192});await wait(800);await snapshot('end');if(probes.length!==1||probes.some(p=>p.accepted)||playedTrace.some(p=>p.g===3))throw Error('future generation probe not rejected');if(fault)throw Error(fault)
 const old=rendered.filter(x=>x.oldEnergy>.015&&x.oldEnergy>2*x.newEnergy),fresh=rendered.filter(x=>x.newEnergy>.015&&x.newEnergy>2*x.oldEnergy);if(!fresh.length)throw Error('missing replacement rendered audio');if(scenario==='audible'&&!old.some(x=>x.endMs<=cutAt*1000))throw Error('missing pre-cut original rendered audio')
 return {accepted,missing,stale,oldAfterCut,maxBuffered,maxHorizon,...evidence(),firstAudioMs:old.length?old[0].startMs-firstAt*1000:null,residualMs:old.length?Math.max(0,old.at(-1).endMs-cutAt*1000):null,preCutOriginalWindows:old.filter(x=>x.endMs<=cutAt*1000).length,scenarioObserved:old.some(x=>x.endMs<=cutAt*1000)?'audible':'pre-audible',secondAudioMs:fresh[0].startMs-cutAt*1000,secondGapMs:Math.max(0,...fresh.slice(1).map((x,i)=>x.startMs-fresh[i].endMs)),renderedSpanMs:fresh.at(-1).endMs-fresh[0].startMs,oldAfterNew:rendered.some(x=>x.startMs>=fresh[0].startMs&&x.oldEnergy>.015),rendered}
 }catch(e){await snapshot('failure');return {error:String(e),accepted,missing,stale,maxBuffered,maxHorizon,...evidence(),oldWindows:rendered.filter(x=>x.oldEnergy>.015&&x.oldEnergy>2*x.newEnergy).length,freshWindows:rendered.filter(x=>x.newEnergy>.015&&x.newEnergy>2*x.oldEnergy).length}}finally{clearInterval(timer);stop();retireEncoder();ctl.close();media.close();a.close();b.close();await ctx.close()}
 },{source,base,diagnostics,lifecycle,identity,mode,fence,scenario,arm,holdingSource,recoverySource,concurrentSource});trials.push({repeat,mode:mode.id,fence,scenario,arm,...result})
 }catch(e){trials.push({repeat,mode:mode.id,fence,scenario,arm,error:String(e)})}finally{await page.close()}
 }
 writeFileSync(process.env.REFERENCE_OUTPUT||'high-delay.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,profile:process.env.REFERENCE_NETWORK_PROFILE,promotionEligible:false,diagnosticOnly:true,trials},null,2))
 if(trials.length!==18||trials.some(t=>!Array.isArray(t.rendered)||!Array.isArray(t.nodeTrace)||!Array.isArray(t.cutTrace)||!Array.isArray(t.probes)||!Array.isArray(t.holdingTrace)||t.maxSharedOccupancy>8))process.exitCode=1
}finally{await browser.close()}
