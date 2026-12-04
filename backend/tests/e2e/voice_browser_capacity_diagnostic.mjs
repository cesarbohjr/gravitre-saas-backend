import {chromium} from 'playwright'
import {readFileSync,writeFileSync} from 'node:fs'
import {createServer} from 'node:http'
const base=readFileSync(new URL('./reference-media-identity.mjs',import.meta.url),'utf8')
const worklet=readFileSync(new URL('./reference-measurement-worklet.js',import.meta.url),'utf8')
const server=createServer((req,res)=>{res.setHeader('Content-Type',req.url==='/worklet.js'?'text/javascript':'text/html');res.end(req.url==='/worklet.js'?worklet:'<!doctype html><title>Capacity diagnostic</title>')})
await new Promise(r=>server.listen(0,'127.0.0.1',r))
const trials=[];let browser
try{
 browser=await chromium.launch({args:['--autoplay-policy=no-user-gesture-required']})
 for(let repeat=1;repeat<=3;repeat++)for(const scenario of ['immediate','capacity','cancel','overflow','paced-control']){
 const page=await browser.newPage()
 try{await page.goto('http://127.0.0.1:'+server.address().port)
 trials.push(await page.evaluate(async({base,scenario,repeat})=>{
 const {generationSlot}=await import(URL.createObjectURL(new Blob([base],{type:'text/javascript'})))
 const ctx=new AudioContext({sampleRate:48000});await ctx.resume();await ctx.audioWorklet.addModule('/worklet.js')
 const bus=ctx.createGain(),tap=new AudioWorkletNode(ctx,'reference-measurement'),silent=ctx.createGain();silent.gain.value=0;bus.connect(ctx.destination);bus.connect(tap).connect(silent).connect(ctx.destination)
 const rendered=[],rows=[],events=[],nodes=new Map(),queue=[];tap.port.onmessage=e=>rendered.push(e.data)
 const clock=()=>ctx.currentTime*1000,wait=ms=>new Promise(r=>setTimeout(r,ms));let epoch=1,next=0,cut=null,failed=false,maxHorizon=0,maxQueue=0,blocked=0
 const log=(event,extra={})=>events.push({event,atMs:clock(),wallMs:performance.now(),epoch,...extra})
 const retire=()=>{cut=clock();log('cut',{pending:queue.length,activeNodes:nodes.size});epoch++;for(const p of queue.splice(0)){p.disposition='cancelled';p.doneMs=clock()}for(const [n,p] of nodes){p.stopRequestedMs=clock();try{n.stop()}catch(e){log('stop-error',{error:String(e)})}}nodes.clear();next=ctx.currentTime}
 const drain=()=>{while(queue.length&&!failed){const p=queue[0];if(p.g!==epoch){queue.shift();p.disposition='stale';p.doneMs=clock();continue}
 const now=ctx.currentTime,at=generationSlot(now,next,p.g===2&&p.seq===0)
 if(at===null){if(p.blockedMs===undefined){p.blockedMs=clock();blocked++;log('capacity-blocked',{seq:p.seq,g:p.g})}if(scenario==='immediate'){p.disposition='horizon-rejected';p.doneMs=clock();queue.shift();failed=true;for(const q of queue.splice(0)){q.disposition='aborted';q.doneMs=clock()}}return}
 queue.shift();const buf=ctx.createBuffer(1,960,48000);buf.copyToChannel(Float32Array.from({length:960},(_,i)=>.1*Math.sin(2*Math.PI*(p.g===1?1100:1700)*(p.seq*960+i)/48000)),0)
 const n=ctx.createBufferSource();n.buffer=buf;n.connect(bus);p.disposition='scheduled';p.admittedMs=now*1000;p.startMs=at*1000;p.endMs=(at+.02)*1000;p.horizonMs=(at+.02-now)*1000;maxHorizon=Math.max(maxHorizon,p.horizonMs);next=at+.02;nodes.set(n,p);n.onended=()=>{p.endedMs=clock();nodes.delete(n)};n.start(at)
 }}
 const arrive=(g,seq)=>{const p={g,seq,arrivalMs:clock(),wallMs:performance.now(),disposition:'pending'};rows.push(p);if(g!==epoch){p.disposition='stale';return}if(failed){p.disposition='aborted';return}if(queue.length>=8){p.disposition='overflow';return}queue.push(p);maxQueue=Math.max(maxQueue,queue.length);drain()}
 const timer=setInterval(drain,1)
 try{
 // Real AudioContext playback of synthetic decoded-frame surrogates.
 // Synchronous bursts are a stress case, not a claim of exact packet timing.
 arrive(1,0);await wait(scenario==='paced-control'?20:285)
 if(scenario==='paced-control'){for(let i=1;i<22;i++){arrive(1,i);await wait(20)}}
 else if(scenario==='cancel'){
 for(let i=1;i<=16;i++)arrive(1,i)
 if(!queue.length)throw Error('cancel did not encounter pending frame')
 retire();arrive(1,17);arrive(2,0);for(let i=1;i<22;i++){await wait(20);arrive(2,i)}
 }else{
 const count=scenario==='overflow'?30:10;for(let i=1;i<count;i++)arrive(1,i)
 for(let i=count;i<count+12;i++){await wait(20);arrive(1,i)}
 }
 await wait(700)
 }finally{clearInterval(timer)}
 const old=rendered.filter(x=>x.oldEnergy>.015&&x.oldEnergy>2*x.newEnergy),fresh=rendered.filter(x=>x.newEnergy>.015&&x.newEnergy>2*x.oldEnergy),gap=x=>x.length?Math.max(0,...x.slice(1).map((v,i)=>v.startMs-x[i].endMs)):null
 const counts={};for(const p of rows)counts[p.disposition]=(counts[p.disposition]||0)+1
 const result={scenario,repeat,rows,events,rendered,counts,maxHorizon,maxQueue,blocked,cut,oldGapMs:gap(old),replacementGapMs:gap(fresh),replacementOnsetMs:cut!==null&&fresh.length?fresh[0].startMs-cut:null,oldAfterNew:fresh.length?rendered.some(x=>x.startMs>=fresh[0].startMs&&x.oldEnergy>.015):null,oldResidualMs:cut!==null&&old.length?Math.max(0,old.at(-1).endMs-cut):null,postCutOldScheduled:cut===null?null:rows.filter(p=>p.g===1&&p.disposition==='scheduled'&&p.admittedMs>=cut).filter(p=>p.stopRequestedMs!==cut).length,maxAdmissionWaitMs:Math.max(0,...rows.filter(p=>p.disposition==='scheduled').map(p=>p.admittedMs-p.arrivalMs)),pending:queue.length}
 await ctx.close();return result
 },{base,scenario,repeat}))
 }catch(e){trials.push({scenario,repeat,error:String(e)})}finally{await page.close()}
 }
}finally{await browser?.close();server.close();writeFileSync('browser-capacity.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,diagnosticOnly:true,promotionEligible:false,trials},null,2))}
if(trials.length!==15||trials.some(t=>t.error||t.pending!==0||t.maxHorizon>180+1e-7||t.maxQueue>8||Object.values(t.counts).reduce((a,b)=>a+b,0)!==t.rows.length||t.counts.pending|| (t.scenario==='immediate'&&!t.counts['horizon-rejected'])||(t.scenario==='capacity'&&(t.counts.overflow||t.counts['horizon-rejected']||t.counts.scheduled!==t.rows.length||!t.blocked))||(t.scenario==='overflow'&&!t.counts.overflow)||(t.scenario==='cancel'&&(!t.counts.cancelled||!t.counts.stale||t.postCutOldScheduled||t.oldAfterNew!==false||t.replacementOnsetMs===null))))process.exitCode=1
