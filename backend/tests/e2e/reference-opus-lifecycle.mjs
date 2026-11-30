// One generation owns one encoder, with bounded outstanding input and
// immutable timestamp association. A codec delay offset is established once.
export class OpusOutputLedger {
 constructor(generation,count,{limit=8}={}){this.generation=generation;this.count=count;this.limit=limit;this.submitted=0;this.next=0;this.offset=null;this.ready=new Map();this.closed=false;this.error=null;this.padding=0}
 submit(seq){if(this.closed||seq!==this.submitted||seq>=this.count||this.submitted-this.next>=this.limit)throw Error('encoder input window');this.submitted++;return seq*20000}
 output(timestamp,duration,payload){
  if(this.closed)return false
  if(!Number.isSafeInteger(timestamp)||duration!==20000||!(payload instanceof Uint8Array)||!payload.length)throw Error('unsupported Opus output shape')
  if(this.offset===null){if(timestamp>0||timestamp< -20000)throw Error('unexpected initial codec timestamp');this.offset=timestamp}
  const seq=(timestamp-this.offset)/20000
  if(!Number.isInteger(seq)||seq<0||seq<this.next||this.ready.has(seq))throw Error('duplicate or misaligned codec timestamp')
  // A single trailing codec-delay packet is explicitly recorded, never sent.
  if(seq===this.count&&this.submitted===this.count&&this.offset<0&&!this.padding){this.padding++;return false}
  if(seq>=this.submitted)throw Error('unsubmitted codec timestamp')
  this.ready.set(seq,{generation:this.generation,seq,payload:payload.slice()});return true
 }
 take(seq){if(this.closed||seq!==this.next)return null;const p=this.ready.get(seq);if(!p)return null;this.ready.delete(seq);this.next++;return p}
 finish(){if(this.closed)return false;if(this.submitted!==this.count||this.next+this.ready.size!==this.count)throw Error('incomplete codec output');return true}
 retire(){this.closed=true;this.ready.clear()}
}
export function generationAccounting(arrivals,rendered,missing,expected){
 return Object.fromEntries(Object.entries(expected).map(([g,n])=>{
  const received=new Set(arrivals.filter(x=>x.g===Number(g)&&x.accepted&&x.seq>=0&&x.seq<n).map(x=>x.seq))
  const played=new Set(rendered.filter(x=>x.g===Number(g)&&x.seq>=0&&x.seq<n).map(x=>x.seq))
  const expired=new Set(missing.filter(x=>x.g===Number(g)&&x.seq>=0&&x.seq<n).map(x=>x.seq))
  return [g,{expected:n,received:received.size,rendered:played.size,expired:expired.size,unreceived:n-received.size,unrendered:n-played.size}]
 }))
}
