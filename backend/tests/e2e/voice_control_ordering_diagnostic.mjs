import {GenerationInbox,DecodeFence,wrap,unwrap} from './reference-codec-contract.mjs'
import {writeFileSync} from 'node:fs'
import assert from 'node:assert/strict'
const session='a'.repeat(32),other='b'.repeat(32)
const scenarios=[
 ['media-before-begin',[[0,'cut'],[1,'media',2,0],[20,'begin',2],[21,'media',2,1],[110,'tick']]],
 ['duplicate-delayed-begin',[[0,'cut'],[1,'begin',2],[2,'media',2,0],[3,'begin',2],[4,'media',2,1],[5,'begin',1]]],
 ['missing-begin',[[0,'cut'],[1,'media',2,0],[2,'media',2,1],[200,'tick']]],
 ['cancel-before-ack',[[0,'begin',2],[1,'media',2,0],[2,'cut'],[3,'ack',2],[4,'media',2,1],[5,'begin',2],[6,'begin',3],[7,'media',3,0]]],
 ['rapid-replacement',[[0,'cut'],[1,'begin',2],[2,'media',2,0],[3,'begin',3],[4,'media',2,1],[5,'media',3,0],[6,'begin',2],[7,'ack',2],[8,'ack',3]]],
 ['reorder-loss-jitter',[[0,'cut'],[10,'media',2,0],[30,'begin',2],[40,'media',2,2],[50,'drop',2,1],[60,'media',2,3],[121,'tick'],[202,'tick'],[210,'media',2,1],[220,'media',2,4],[230,'media',2,4]]],
 ['unauthorized-future-and-session',[[0,'cut'],[1,'media',3,0],[2,'begin',3],[3,'begin',2],[4,'foreign',2,0],[5,'media',3,0],[6,'media',2,0]]],
 ['overflow-window',[[0,'cut'],[1,'begin',2],...Array.from({length:9},(_,i)=>[2+i,'media',2,i+1]),[100,'tick'],[200,'tick']]]
]
async function run(name,events){
 const inbox=new GenerationInbox(session,'opus'),rows=[],controls=[],missing=[],admitted=[];let now=0,maxPending=0
 const fence=new DecodeFence(inbox,()=>({close(){},async decode(p){return p.payload}}))
 inbox.begin(1)
 const drain=async()=>{for(;;){const item=inbox.take(now);if(!item)break;if(item.kind==='missing'){missing.push({g:inbox.generation,seq:item.seq,at:now});continue}
 const p=item.packet,row=rows.find(r=>r.packet===p);assert(row);const data=await fence.decode(item);if(data&&inbox.current(item.epoch)){row.status='admitted';admitted.push({g:p.generation,seq:p.seq,epoch:item.epoch,at:now})}else row.status='retired'}}
 const retirePending=()=>{for(const {m} of inbox.pending.values()){const row=rows.find(r=>r.packet===m);if(row)row.status='retired'}}
 for(const [t,kind,g,seq] of events){now=t
 if(kind==='cut'){retirePending();inbox.cut();fence.retire();controls.push({kind,at:t,epoch:inbox.epoch})}
 else if(kind==='begin'){const expected=g===inbox.generation+1&&g>inbox.retired;if(expected)retirePending();const ok=inbox.begin(g);assert.equal(ok,expected);if(ok)fence.retire();controls.push({kind,g,ok,at:t,epoch:inbox.epoch})}
 else if(kind==='ack'){controls.push({kind,g,at:t,authoritative:false})}
 else if(kind==='drop'){rows.push({g,seq,at:t,status:'transport-drop'})}
 else if(kind==='media'||kind==='foreign'){const p=unwrap(wrap(kind==='foreign'?other:session,g,seq,new Uint8Array([1]),'opus'));const ok=inbox.accept(p,now);rows.push({g,seq,at:t,packet:p,status:ok?'pending':'rejected',receiverGeneration:inbox.generation,retired:inbox.retired,epoch:inbox.epoch});if(g!==inbox.generation||g<=inbox.retired||kind==='foreign')assert.equal(ok,false);maxPending=Math.max(maxPending,inbox.pending.size)}
 await drain()
 }
 for(let i=0;i<10;i++){now+=81;await drain()}
 retirePending();inbox.close();fence.retire()
 assert(maxPending<=8);assert(rows.every(r=>r.status!=='pending'))
 for(const a of admitted){const row=rows.find(r=>r.g===a.g&&r.seq===a.seq&&r.status==='admitted');assert(row&&row.receiverGeneration===a.g&&row.retired<a.g)}
 const counts={};for(const r of rows){delete r.packet;counts[r.status]=(counts[r.status]||0)+1}
 return {name,rows,controls,missing,admitted,counts,maxPending,deliveryComplete:rows.every(r=>r.status==='admitted'||r.status==='retired')}
}
const results=[]
for(const [name,events] of scenarios)results.push(await run(name,events))
// Explicitly exercise a decoder callback that crosses cancellation.
const inbox=new GenerationInbox(session,'opus');inbox.begin(1);inbox.accept(unwrap(wrap(session,1,0,new Uint8Array([1]),'opus')),0)
let release;const fence=new DecodeFence(inbox,()=>({close(){},decode(){return new Promise(r=>{release=r})}}))
const old=fence.decode(inbox.take(0));inbox.cut();fence.retire();inbox.begin(2);release(new Uint8Array([1]));assert.equal(await old,null)
const early=results.find(r=>r.name==='media-before-begin');assert.equal(early.rows[0].status,'rejected');assert(early.missing.some(r=>r.g===2&&r.seq===0))
writeFileSync('control-ordering.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,scope:'deterministic application event injection; synthetic decoder admission, not acoustic rendering or actual network impairment',promotionEligible:false,results,lateDecoderBlocked:true,earlyMediaDeliveryDefect:true},null,2))
