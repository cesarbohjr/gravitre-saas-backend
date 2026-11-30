import {generationSlot} from './reference-media-identity.mjs'
import {writeFileSync} from 'node:fs'
import assert from 'node:assert/strict'
// Synthetic replay of reported 284.9ms stall plus eight sub-ms arrivals.
// Virtual audio clock: no claim of browser/device acoustic verification.
const arrivals=[0,284.9,...Array.from({length:8},(_,i)=>285.1+i*.2),...Array.from({length:12},(_,i)=>305.1+i*20)]
function replay(mode,cancelAt=null){
 let now=0,next=0,epoch=1,queue=[],rows=[],maxHorizon=0,retired=false,cut=null
 const schedule=()=>{
  while(queue.length){
   const p=queue[0]
   if(p.epoch!==epoch){rows.push({...p,event:'stale-dropped',now});queue.shift();continue}
   const slot=generationSlot(now/1000,next,p.seq===0)
   if(slot===null){if(mode==='immediate'){rows.push({...p,event:'horizon-rejected',now});retired=true;return}return}
   queue.shift();next=slot+.02;const horizon=next-now/1000;maxHorizon=Math.max(maxHorizon,horizon);rows.push({...p,event:'scheduled',now,startMs:slot*1000,endMs:next*1000,horizonMs:horizon*1000})
  }
 }
 let i=0
 for(let tick=0;tick<=2000&&!retired;tick++){
  now=tick
  if(cancelAt!==null&&cut===null&&now>=cancelAt){cut=now;epoch++;for(const p of queue)rows.push({...p,event:'cancelled',now});queue=[];next=now/1000;rows.push({event:'cut',now,epoch})}
  while(i<arrivals.length&&arrivals[i]<=now){const p={seq:i,epoch:1,arrivalMs:arrivals[i++]};if(p.epoch!==epoch)rows.push({...p,event:'stale-dropped',now});else if(queue.length>=8)rows.push({...p,event:'queue-full',now});else queue.push(p)}
  schedule()
 }
 return {mode,cancelAt,cut,maxHorizonMs:maxHorizon*1000,rows,retired,remaining:queue.length}
}
const arms=[replay('immediate'),replay('capacity-wait'),replay('capacity-wait',290)]
writeFileSync(process.env.BURST_OUTPUT||'burst.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,diagnosticOnly:true,promotionEligible:false,arrivals,arms},null,2))
assert(arms[0].rows.some(r=>r.event==='horizon-rejected'))
assert(arms.every(a=>a.maxHorizonMs<=180+1e-9))
assert(arms[2].rows.some(r=>r.event==='cancelled'))
assert(!arms[2].rows.some(r=>r.event==='scheduled'&&r.now>=arms[2].cut&&r.epoch===1))
assert(arms[1].remaining===0)
