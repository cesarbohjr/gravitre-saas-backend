import {chromium} from 'playwright'
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs'
import {createServer} from 'node:http'
const lifecycle=readFileSync(new URL('./reference-opus-lifecycle.mjs',import.meta.url),'utf8')
const identity=readFileSync(new URL('./opus_decoder_identity.mjs',import.meta.url),'utf8')
const worklet=readFileSync(new URL('./reference-measurement-worklet.js',import.meta.url),'utf8')
const server=createServer((req,res)=>{res.setHeader('Content-Type',req.url==='/worklet.js'?'text/javascript':'text/html');res.end(req.url==='/worklet.js'?worklet:'<!doctype html><title>Paired decoder</title>')})
await new Promise(r=>server.listen(0,'127.0.0.1',r))
const trials=[];let browser
try{
 browser=await chromium.launch({args:['--autoplay-policy=no-user-gesture-required']})
 for(let repeat=1;repeat<=3;repeat++){
 const page=await browser.newPage()
 try{
 await page.goto('http://127.0.0.1:'+server.address().port)
 trials.push(await page.evaluate(async({lifecycle,identity,repeat})=>{
 const {OpusOutputLedger}=await import(URL.createObjectURL(new Blob([lifecycle],{type:'text/javascript'})))
 const {DecoderIdentity}=await import(URL.createObjectURL(new Blob([identity],{type:'text/javascript'})))
 const config={codec:'opus',sampleRate:48000,numberOfChannels:1},wait=ms=>new Promise(r=>setTimeout(r,ms))
 const encode=async(g,count)=>{
 const l=new OpusOutputLedger(g,count,{limit:count});let fault
 const e=new AudioEncoder({output:c=>{try{const p=new Uint8Array(c.byteLength);c.copyTo(p);l.output(c.timestamp,c.duration,p)}catch(x){fault=String(x)}},error:x=>{fault=String(x)}})
 try{e.configure({...config,bitrate:48000,opus:{frameDuration:20000}})
 for(let i=0;i<count;i++){const d=new AudioData({format:'f32',sampleRate:48000,numberOfFrames:960,numberOfChannels:1,timestamp:l.submit(i),data:Float32Array.from({length:960},(_,k)=>.1*Math.sin(2*Math.PI*(g===1?1100:1700)*(i*960+k)/48000))});try{e.encode(d)}finally{d.close()}}
 l.beginFlush();await e.flush();if(fault)throw Error(fault);l.finish()
 return Array.from({length:count},(_,seq)=>{const p=l.take(seq);if(!p)throw Error('missing encoded packet');return {g,seq,bytes:p.payload}})
 }finally{e.close()}
 }
 const original=await encode(1,13),replacement=await encode(2,100)
 const hash=async packets=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new Uint8Array(packets.flatMap(p=>[p.bytes.length>>8,p.bytes.length&255,...p.bytes]))))).map(x=>x.toString(16).padStart(2,'0')).join('')
 const hashes={original:await hash(original),replacement:await hash(replacement)}
 const measure=(x,hz)=>{let sum=0,peak=0,re=0,im=0,n=0;for(let i=0;i<x.length;i++){const v=x[i],w=.5-.5*Math.cos(2*Math.PI*i/(x.length-1)),a=2*Math.PI*hz*i/48000;sum+=v*v;peak=Math.max(peak,Math.abs(v));re+=v*w*Math.cos(a);im+=v*w*Math.sin(a);n+=w}return {rms:Math.sqrt(sum/x.length),peak,energy:2*Math.hypot(re,im)/n,first:x[0],last:x.at(-1)}}
 const arm=async mode=>{
 const ctx=new AudioContext({sampleRate:48000}),rendered=[],frames=[],nodes=new Set(),errors=[],injections=[],decoderTrace=[];let identities=null,epoch=0,decoder=null,pending=null,next=0,cut=null,held=null,stale=0
 await ctx.resume();await ctx.audioWorklet.addModule('/worklet.js')
 const bus=ctx.createGain(),tap=new AudioWorkletNode(ctx,'reference-measurement'),silent=ctx.createGain();silent.gain.value=0;bus.connect(ctx.destination);bus.connect(tap).connect(silent).connect(ctx.destination);tap.port.onmessage=e=>rendered.push(e.data)
 const retire=()=>{identities?.retire();epoch++;if(decoder&&decoder.state!=='closed')decoder.close();decoder=null;for(const n of nodes){try{n.stop()}catch{}}nodes.clear();next=ctx.currentTime}
 const deliver=(own,p,x,started)=>{
 if(own!==epoch){stale++;injections.push({g:p.g,seq:p.seq,decodedFrames:x.length,deliveredMs:ctx.currentTime*1000,blocked:true});return}
 if(x.length!==960)throw Error('unexpected frame length')
 const at=Math.max(ctx.currentTime+.01,next),buf=ctx.createBuffer(1,960,48000);buf.copyToChannel(x,0);const node=ctx.createBufferSource();node.buffer=buf;node.connect(bus);node.start(at);nodes.add(node);node.onended=()=>nodes.delete(node);next=at+.02
 const prior=frames.at(-1);frames.push({g:p.g,seq:p.seq,timestamp:p.seq*20000,decodeMs:performance.now()-started,scheduledMs:at*1000,scheduledGapMs:prior?.g===p.g?at*1000-prior.scheduledMs-20:null,boundaryJump:prior?.g===p.g?Math.abs(x[0]-prior.last):null,...measure(x,p.g===1?1100:1700)})
 }
 const begin=()=>{const own=++epoch,ledger=new DecoderIdentity(own,{streaming:mode==='streaming'});identities=ledger;decoder=new AudioDecoder({output:d=>{const q=own===epoch?pending:null,expected=q?q.p.seq*20000:null,row={epoch:own,currentEpoch:epoch,g:q?.p.g??null,seq:q?.p.seq??null,expectedTimestamp:expected,actualTimestamp:d.timestamp,residualUs:expected===null?null:d.timestamp-expected,duration:d.duration,frames:d.numberOfFrames,accepted:false,callbackMs:performance.now()};decoderTrace.push(row);try{if(!ledger.output(own,d.timestamp,d.numberOfFrames,d.duration)){stale++;return}if(!q)throw Error('missing decoder request');row.accepted=true;row.normalized=row.residualUs===-1;const x=new Float32Array(d.numberOfFrames);d.copyTo(x,{planeIndex:0,format:'f32-planar'});pending=null;if(q.hold){held=()=>deliver(own,q.p,x,q.started);q.resolve()}else{deliver(own,q.p,x,q.started);q.resolve()}}catch(e){row.error=String(e);errors.push(String(e));if(own===epoch){pending?.reject(e);pending=null}}finally{d.close()}},error:e=>{errors.push(String(e));pending?.reject(e);pending=null}});decoder.configure(config)}
 const play=async(p,hold=false)=>{
 let timer;const d=decoder,started=performance.now();identities.submit(p.seq)
 const output=new Promise((resolve,reject)=>{pending={p,hold,started,resolve,reject};timer=setTimeout(()=>reject(Error('decoder output timeout')),2000)})
 try{d.decode(new EncodedAudioChunk({type:'key',timestamp:p.seq*20000,duration:20000,data:p.bytes}));await Promise.all([output,mode==='per-packet-flush'?d.flush():Promise.resolve()])}finally{clearTimeout(timer)}
 }
 try{begin();let start=performance.now();for(const p of original.slice(0,12)){await play(p);await wait(Math.max(0,start+(p.seq+1)*20-performance.now()))}
 await play(original[12],true);if(!held)throw Error('no genuine decoder output captured')
 cut=ctx.currentTime*1000;retire();await wait(30);begin();start=performance.now()
 for(const p of replacement){await play(p);if(p.seq===3){held();held=null}await wait(Math.max(0,start+(p.seq+1)*20-performance.now()))}
 await decoder.flush();await wait(600)
 }catch(e){errors.push(String(e))}finally{retire();await ctx.close()}
 const fresh=rendered.filter(x=>x.newEnergy>.015&&x.newEnergy>2*x.oldEnergy),old=rendered.filter(x=>x.oldEnergy>.015&&x.oldEnergy>2*x.newEnergy)
 return {mode,hashes,frames,rendered,decoderTrace,errors,cutMs:cut,injections,stale,firstReplacementMs:fresh.length?fresh[0].startMs-cut:null,gapMs:fresh.length?Math.max(0,...fresh.slice(1).map((x,i)=>x.startMs-fresh[i].endMs)):null,residualMs:old.length?Math.max(0,old.at(-1).endMs-cut):null,oldAfterNew:fresh.length?rendered.some(x=>x.startMs>=fresh[0].startMs&&x.oldEnergy>.015):null}
 }
 const arms=[];for(const mode of (repeat%2?['per-packet-flush','streaming']:['streaming','per-packet-flush']))arms.push(await arm(mode));return {repeat,hashes,arms}
 },{lifecycle,identity,repeat}))
 }catch(e){trials.push({repeat,error:String(e)})}finally{await page.close()}
 }
}finally{await browser?.close();server.close();mkdirSync('opus-paired-evidence',{recursive:true});writeFileSync('opus-paired-evidence/paired.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,promotionEligible:false,trials},null,2))}
if(trials.length!==3||trials.some(t=>t.error||t.arms?.length!==2||t.arms.some(a=>a.errors.length||a.frames.filter(f=>f.g===2).length!==100||a.injections.length!==1||!a.injections[0].blocked)))process.exitCode=1
