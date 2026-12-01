// Diagnostic only: capability-bound proof stream from trusted loopback server.
export function sampleTimestamp(pts){
 if(!Number.isSafeInteger(pts)||pts<0||pts%960!==0)throw Error('invalid source PTS');
 const us=pts/960*20000;if(!Number.isSafeInteger(us))throw Error('timestamp overflow');return us
}
// WebCodecs may quantize its internal clock down by one microsecond.
 // Resolve only a unique outstanding canonical slot, never alter RTP identity.
export function decoderSlot(outputs,actual){
 if(!Number.isSafeInteger(actual))return null;
 const candidates=[actual,actual+1].filter(t=>outputs.has(t));
 return candidates.length===1?candidates[0]:null
}
export class LiveReceiver{
 constructor({session,port,makeDecoder,now=()=>performance.now(),limit=32,deadline=180,clockMode='continuous',recovery='serialized'}){
  Object.assign(this,{session,port,makeDecoder,now,limit,deadline,clockMode,recovery,handoff:0,missing:new Map(),lastPCM:null,lastPCMIndex:-1,concealedRun:0,horizon:null,submission:0,discontinuous:false,active:0,retired:0,epoch:0,next:0,pcmSeq:0,decoder:null,rows:new Map(),proofs:new Map(),ready:new Map(),outputs:new Map(),trace:[],errors:[],peak:0,credits:new Set(),lastProof:null});
  if(!['serialized','deadline','conceal'].includes(recovery))throw Error('invalid recovery');
  if(!['continuous','reset'].includes(clockMode))throw Error('invalid decoder clock mode');
  port.postMessage({type:'init',session})
 }
 event(type,extra={}){this.trace.push({type,at:this.now(),g:this.active,...extra})}
 key(p){return [p.ssrc,p.timestamp,p.digest].join(':')}
 validIdentity(p){return Number.isInteger(p?.ssrc)&&p.ssrc>=0&&p.ssrc<=0xffffffff&&Number.isInteger(p.timestamp)&&p.timestamp>=0&&p.timestamp<=0xffffffff&&/^[0-9a-f]{64}$/.test(p.digest)}
 size(){return this.rows.size+this.proofs.size+this.ready.size+this.outputs.size}
 capacity(){return this.size()<this.limit}
 highwater(){this.peak=Math.max(this.peak,this.size())}
 rendered(event){if(event.generation!==this.active)return;if(event.type==='horizon'){this.horizon={at:this.now(),frames:event.remainingFrames,frame:event.frame};return;}if(event.type==='rendered'){if(!this.credits.delete(event.seq))this.errors.push('unexpected render credit');else this.event('rendered',{seq:event.seq,frame:event.frame})}else if(event.type==='reject'){this.errors.push('worklet rejected PCM');this.event('render-reject',{seq:event.seq})}}
 armHandoff(g){
  if(this.active||!this.retired||this.handoff||g!==this.retired+1)throw Error('invalid handoff');
  this.handoff=g;this.event('handoff-armed',{generation:g})
 }
 abortHandoff(){
  if(!this.handoff)return;
  this.rows.clear();this.proofs.clear();this.handoff=0;this.event('handoff-aborted')
 }
 stageProof(p,session){
  if(!this.handoff||this.active||session!==this.session)return this.reject('handoff-not-armed');
  const q=p?.provenance;
  if(!this.validIdentity(p)||!q||q.digest!==p.digest||q.generation!==p.generation||q.epoch!==q.generation||!Number.isSafeInteger(q.index)||q.index<0||q.encoder_pts!==q.index*960)return this.reject('invalid-proof');
  try{sampleTimestamp(q.source_pts)}catch{return this.reject('invalid-timestamp')}
  const k=this.key(p);
  if(q.generation!==this.handoff){if(q.generation<=this.retired)this.rows.delete(k);return this.reject('handoff-generation')}
  if(this.proofs.has(k))return this.reject('duplicate-proof');
  if(!this.capacity())return this.reject('handoff-capacity');
  this.proofs.set(k,{p:Object.freeze({...p,provenance:Object.freeze({...q})}),at:this.now()});
  this.event('handoff-proof',{index:q.index,key:k});this.highwater();return true
 }
 stageMedia(row,session){
  if(!this.handoff||this.active||session!==this.session)return this.reject('handoff-not-armed');
  if(!this.validIdentity(row)||!Array.isArray(row.payload)||row.payload.length<1||row.payload.length>4096)return this.reject('invalid-media');
  const k=this.key(row);if(this.rows.has(k))return this.reject('duplicate-media');
  if(!this.capacity())return this.reject('handoff-capacity');
  this.rows.set(k,{row,at:this.now()});this.event('handoff-media',{key:k});this.highwater();return true
 }
 begin(g){
  if(this.active||g!==this.retired+1||(this.handoff&&this.handoff!==g))throw Error('invalid BEGIN');
  this.tick();
  const staged=this.handoff===g;this.handoff=0;
  this.active=g;this.next=0;this.pcmSeq=0;this.discontinuous=false;this.missing.clear();this.lastPCM=null;this.lastPCMIndex=-1;this.concealedRun=0;this.horizon=null;
  this.port.postMessage({type:'begin',session:this.session,generation:g});
  this.openDecoder();this.event('begin');
  if(staged){for(const [k,v] of this.proofs){this.lastProof=v.p;this.join(k)}this.event('handoff-released')}
 }
 openDecoder(){const g=this.active,epoch=++this.epoch;this.submission=0;this.decoder=this.makeDecoder(d=>this.decoded(d,g,epoch),e=>{if(this.active===g&&this.epoch===epoch)this.errors.push(String(e))})
 }
 cut(){
  const g=this.active;if(!g)throw Error('no active generation');
  for(const [ts,p] of this.outputs)this.event('decode-cancelled',{...p,ts,reason:'cut'});
  this.active=0;this.retired=g;this.epoch++;this.port.postMessage({type:'cut',session:this.session,generation:g});
  const decoder=this.decoder;this.decoder=null;decoder?.reset();decoder?.close();
  this.ready.clear();this.outputs.clear();this.proofs.clear();this.rows.clear();this.credits.clear();this.lastProof=null;this.missing.clear();this.lastPCM=null;this.lastPCMIndex=-1;this.concealedRun=0;this.horizon=null;this.event('cut',{retired:g})
 }
 reject(reason,extra={}){this.event('reject',{reason,...extra});return false}
 proof(p,session){
  if(session!==this.session)return this.reject('foreign');
  const q=p?.provenance;
  if(!this.validIdentity(p)||!q||q.digest!==p.digest||q.generation!==p.generation||q.epoch!==q.generation||!Number.isSafeInteger(q.index)||q.index<0||q.encoder_pts!==q.index*960)return this.reject('invalid-proof');
  try{sampleTimestamp(q.source_pts)}catch{return this.reject('invalid-timestamp')}
  if(q.generation<=this.retired)return this.reject('stale');
  if(q.generation!==this.active)return this.reject('future');
  if(q.index<this.next||this.ready.has(q.index))return this.reject('duplicate');
  const k=this.key(p);if(this.proofs.has(k))return this.reject('duplicate-proof');
  if(!this.rows.has(k)&&!this.capacity())return this.reject('capacity');
  this.lastProof=p;this.proofs.set(k,{p:Object.freeze({...p,provenance:Object.freeze({...q})}),at:this.now()});this.event('proof-arrival',{index:q.index,key:k});this.join(k);this.highwater();return true
 }
 media(row,session){
  if(session!==this.session)return this.reject('foreign');
  if(!this.active)return this.reject('no-active');
  if(!this.validIdentity(row)||!Array.isArray(row.payload)||row.payload.length<1||row.payload.length>4096)return this.reject('invalid-media');
  const k=this.key(row);if(this.rows.has(k))return this.reject('duplicate-media');
  if(!this.proofs.has(k)&&!this.capacity())return this.reject('capacity');
  this.rows.set(k,{row,at:this.now()});this.event('media-arrival',{key:k});this.join(k);this.highwater();return true
 }
 join(k){
  const a=this.rows.get(k),b=this.proofs.get(k);if(!a||!b)return;
  this.rows.delete(k);this.proofs.delete(k);
  const p=b.p,q=p.provenance;
  if(a.row.sequence!==null&&a.row.sequence!==p.sequence){this.errors.push('sequence mismatch');return}
  if(q.generation!==this.active||q.index<this.next||this.ready.has(q.index)){this.reject('stale-or-duplicate');return}
  if(Math.abs(a.at-b.at)>=this.deadline){this.event('unmatched-expired',{side:'late-pair',age:Math.abs(a.at-b.at)});return}
  this.ready.set(q.index,{row:a.row,p,at:Math.min(a.at,b.at),matchedAt:this.now()});this.event('matched',{index:q.index,sourcePts:q.source_pts,key:k,mediaAt:a.at,proofAt:b.at})
 }
 tick(){
  const t=this.now();
  for(const map of [this.rows,this.proofs])for(const [k,v] of map)if(t-v.at>=this.deadline){map.delete(k);this.event('unmatched-expired',{side:map===this.rows?'media':'proof',age:t-v.at,key:k,index:v.p?.provenance.index??null})}
  if(!this.decoder)return;
  const horizonMs=this.horizon?Math.max(0,this.horizon.frames/48-(t-this.horizon.at)):null;
  // Observe only holes within the existing 32-slot window. Their ages run concurrently.
  if(this.recovery!=='serialized')for(const [i,v] of this.ready){for(let k=this.next;k<i&&k<this.next+this.limit;k++){if(!this.ready.has(k)&&!this.missing.has(k))this.missing.set(k,v.matchedAt)}}
  for(const k of this.missing.keys())if(k<this.next||this.ready.has(k))this.missing.delete(k);
  for(let n=0;n<8;n++){
   if(this.errors.length||this.decoder.decodeQueueSize>=4||this.outputs.size>=4||this.outputs.size+this.credits.size>=8)return;
   let v=this.ready.get(this.next);
   if(!v){
    const higher=[...this.ready].filter(([i])=>i>this.next).sort((a,b)=>a[0]-b[0])[0];if(!higher)return;
    const observed=this.recovery==='serialized'?higher[1].at:(this.missing.get(this.next)??higher[1].matchedAt);
    const age=t-observed,baseWait=this.recovery==='serialized'?this.deadline:Math.min(80,Math.max(20,(horizonMs??40)-20));
    // A one-sided arrival is evidence of a possibly delayed join, not authority
    // to decode. RTP timestamp inference affects waiting only, never admission.
    const p=higher[1].p,expectedTimestamp=(p.timestamp-(p.provenance.index-this.next)*960)>>>0;
    const pendingProof=[...this.proofs.values()].some(v=>v.p.provenance.index===this.next);
    const pendingMedia=[...this.rows.values()].some(v=>v.row.ssrc===p.ssrc&&v.row.timestamp===expectedTimestamp);
    const grace=this.recovery==='deadline'&&(pendingProof||pendingMedia)?40:0;
    const waitMs=Math.min(this.deadline,baseWait+grace);
    if(age<waitMs)return;
    // Concealment is explicitly synthetic, never attributed to missing encoded bytes.
    // Only a previously decoded frame of this same active generation can seed it.
    if(this.recovery==='conceal'&&this.outputs.size)return;
    const index=this.next;this.event('gap',{index,waitMs:age,policyMs:waitMs,readyAge:t-higher[1].matchedAt,pendingProof,pendingMedia,graceMs:grace,decoderQueue:this.decoder.decodeQueueSize,pending:this.outputs.size,horizonMs});
    this.next++;this.missing.delete(index);this.discontinuous=true;
    if(this.recovery==='conceal'&&this.lastPCM&&this.lastPCMIndex===index-1&&this.concealedRun<2){
     const samples=this.lastPCM.map((x,i)=>x*.65*(1-i/960)),seq=this.pcmSeq++;
     this.lastPCM=samples.slice();this.lastPCMIndex=index;this.concealedRun++;this.credits.add(seq);
     this.port.postMessage({type:'pcm',session:this.session,generation:this.active,seq,samples,concealed:true},[samples.buffer]);
     this.event('conceal',{seq,index,synthetic:true,epoch:this.epoch});
    }
    continue
   }
   if(this.discontinuous&&this.clockMode==='reset'){
    if(this.outputs.size||this.decoder.decodeQueueSize)return;
    const old=this.decoder;this.epoch++;old.reset();old.close();this.openDecoder();this.event('decoder-discontinuity-reset',{index:this.next});
   }
   this.discontinuous=false;this.ready.delete(this.next);
   const q=v.p.provenance,sourceUs=sampleTimestamp(q.source_pts),ts=this.submission*20000;
   if(q.generation!==this.active){this.reject('stale');continue}
   this.outputs.set(ts,Object.freeze({g:this.active,epoch:this.epoch,index:this.next,sourceUs,sourcePts:q.source_pts,digest:q.digest,at:t}));this.next++;this.submission++;
   try{this.decoder.decode(new EncodedAudioChunk({type:'key',timestamp:ts,duration:20000,data:Uint8Array.from(v.row.payload)}));this.event('decode',{index:q.index,ts,sourceUs,epoch:this.epoch,digest:q.digest,readyAge:t-v.matchedAt,decoderQueue:this.decoder.decodeQueueSize,pending:this.outputs.size,horizonMs})}catch(e){this.outputs.delete(ts);this.errors.push(String(e))}
  }
 }
 decoded(d,g,epoch){
  try{
   if(this.active!==g||this.epoch!==epoch){this.event('retired-output',{retired:g});return}
   const canonical=decoderSlot(this.outputs,d.timestamp),expected=this.outputs.get(canonical);
   if(!expected||expected.epoch!==epoch||d.numberOfFrames!==960||d.sampleRate!==48000){this.event('invalid-output',{actual:d.timestamp,frames:d.numberOfFrames,rate:d.sampleRate,pending:[...this.outputs.keys()]});this.errors.push('invalid decoder output');return}
   this.outputs.delete(canonical);
   if(canonical!==d.timestamp)this.event('timestamp-quantized',{actual:d.timestamp,canonical,index:expected.index});
   const samples=new Float32Array(960);d.copyTo(samples,{planeIndex:0,format:'f32-planar'});
   if(!samples.every(x=>Number.isFinite(x)&&Math.abs(x)<=1)){this.errors.push('invalid PCM');return}
   this.lastPCM=samples.slice();this.lastPCMIndex=expected.index;this.concealedRun=0;
   const seq=this.pcmSeq++;this.credits.add(seq);this.port.postMessage({type:'pcm',session:this.session,generation:g,seq,samples},[samples.buffer]);this.event('pcm',{seq,index:expected.index,ts:canonical,actualTs:d.timestamp,sourceUs:expected.sourceUs,sourcePts:expected.sourcePts,epoch,digest:expected.digest})
  }catch(e){this.errors.push(String(e))}finally{d.close()}
 }
}
