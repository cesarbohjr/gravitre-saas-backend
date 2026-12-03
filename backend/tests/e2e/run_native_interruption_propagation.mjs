import {chromium} from 'playwright'
import {writeFileSync} from 'node:fs'
const browser=await chromium.launch({args:['--autoplay-policy=no-user-gesture-required']})
const trials=[]
const tone=(rows,hz)=>rows.filter(s=>hz===1100?s.oldEnergy>.015&&s.oldEnergy>2*s.newEnergy:s.newEnergy>.015&&s.newEnergy>2*s.oldEnergy)
function analyze(t){
 const cut=t.interruptPerfMs,offset=t.clockSync?.offsetMs,server=t.server??[],after=(name)=>server.find(s=>s.boundary===name&&Number.isFinite(cut)&&s.monotonicMs-offset>=cut)
 const eventNames=['marker_committed','cancel_requested','producer_cancelled','output_interrupt_enter','track_interrupt_before','track_interrupt_after_native','track_clear','output_interrupt_exit','interrupt_forwarded','server_output']
 const boundaries=Object.fromEntries(eventNames.map(n=>{const e=after(n);return [n,e?{relativeMs:e.monotonicMs-offset-cut,depth:e.depth??null,frequency:e.frequency??null}:null]}))
 const dequeues=server.filter(s=>s.boundary==='track_dequeue'&&Number.isFinite(s.frequency))
 const old=dequeues.filter(s=>Math.abs(s.frequency-1100)<100),fresh=dequeues.filter(s=>Math.abs(s.frequency-1700)<100)
 const relative=s=>s&&Number.isFinite(cut)&&Number.isFinite(offset)?s.monotonicMs-offset-cut:null
 const pre=t.preGateSamples??[],post=t.workletSamples??[]
 const audio=(rows)=>{const a=tone(rows,1100),b=tone(rows,1700).filter(s=>s.startMs>=t.interrupt);return {lastOldEndRelativeMs:a.length&&Number.isFinite(t.interrupt)?a.at(-1).endMs-t.interrupt:null,firstNewStartRelativeMs:b.length?b[0].startMs-t.interrupt:null,oldAfterNew:b.length?a.some(s=>s.startMs>=b[0].startMs):null}}
 const jitter=[];for(let i=1;i<(t.receiverSnapshots??[]).length;i++){const a=t.receiverSnapshots[i-1],b=t.receiverSnapshots[i];if(a.id!==b.id)continue;const n=b.emitted-a.emitted,d=b.delay-a.delay;if(n>0&&d>=0&&Number.isFinite(d))jitter.push({fromMs:a.perfMs-cut,toMs:b.perfMs-cut,emitted:n,meanResidenceMs:1000*d/n,packetsReceivedDelta:Number.isFinite(b.packetsReceived-a.packetsReceived)?b.packetsReceived-a.packetsReceived:null})}
 const lastOldSenderDequeueMs=relative(old.at(-1)),transportCutMs=boundaries.output_interrupt_enter?.relativeMs??null
 const preGate=audio(pre),rendered=audio(post)
 const delta=(later,earlier)=>Number.isFinite(later)&&Number.isFinite(earlier)?later-earlier:null
 return {clockUncertaintyMs:t.clockSync?.uncertaintyMs??null,boundaries,lastOldSenderDequeueMs,firstNewSenderDequeueMs:relative(fresh[0]),preGate,rendered,
  oldDequeuesAfterTransportCut:Number.isFinite(transportCutMs)?old.filter(s=>relative(s)>transportCutMs).length:null,
  lastOldDequeueAfterTransportCutMs:delta(lastOldSenderDequeueMs,transportCutMs),
  estimatedOldTailAfterLastDequeueMs:delta(preGate.lastOldEndRelativeMs,lastOldSenderDequeueMs),
  jitter,transportSnapshotCount:t.transportSnapshots?.length??0,limitations:['RTC stats are aggregate counters, not per-generation RTP identities','pre-gate and rendered worklets measure browser graph output, not physical speaker output','clock synchronization uses minimum RTT midpoint; cross-clock differences have uncertainty','old-tone sender and receiver observations are not packet identity; tail estimate also includes encoder/network/decoder and browser timing']}
}
try{for(let repeat=1;repeat<=10;repeat++)for(const senderClear of repeat%2?[false,true]:[true,false]){
 const page=await browser.newPage();try{await page.goto('http://127.0.0.1:8797/');await page.waitForFunction(()=>typeof window.runReference==='function');const result=await page.evaluate(c=>window.runReference(c),{chunkMs:10,targetMs:0,senderClear,worklet:true,preGateTap:true});trials.push({repeat,senderClear,...result,propagation:analyze(result)})}catch(e){trials.push({repeat,senderClear,error:String(e)})}finally{await page.close()}}
 const failures=trials.filter(t=>t.error||!Number.isFinite(t.interruptResidualMs)||t.interruptResidualMs>=300||!Number.isFinite(t.secondGapMs)||t.secondGapMs>100||t.oldToneAfterSecond!==false)
 const evidenceComplete=trials.length===20&&trials.every(t=>!t.error&&t.propagation?.transportSnapshotCount>0&&t.receiverSnapshots?.length>1&&t.preGateSamples?.length>0&&t.workletSamples?.length>0&&Number.isFinite(t.propagation.clockUncertaintyMs)&&t.propagation.boundaries.cancel_requested&&t.propagation.boundaries.track_interrupt_after_native)
 writeFileSync('native-interruption-propagation.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,synthetic:true,promotionEligible:false,evidenceComplete,screeningFailures:failures.map(t=>({repeat:t.repeat,senderClear:t.senderClear,error:t.error,residual:t.interruptResidualMs,gap:t.secondGapMs})),trials},null,2));if(!evidenceComplete||failures.length){
  const compact=trials.map(t=>({repeat:t.repeat,senderClear:t.senderClear,error:t.error,oldDequeuesAfterTransportCut:t.propagation?.oldDequeuesAfterTransportCut,lastOldDequeueAfterTransportCutMs:t.propagation?.lastOldDequeueAfterTransportCutMs,estimatedOldTailAfterLastDequeueMs:t.propagation?.estimatedOldTailAfterLastDequeueMs,rendered:t.propagation?.rendered,residualMs:t.interruptResidualMs}))
  console.error(JSON.stringify({evidenceComplete,failedTrials:failures.length,propagation:compact}))
  process.exitCode=1
 }
}finally{await browser.close()}
