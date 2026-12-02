// One generation owns one encoder, with bounded outstanding input and
// immutable timestamp association. A codec delay offset is established once.
export class OpusOutputLedger {
 constructor(generation,count,{limit=8}={}){this.generation=generation;this.count=count;this.limit=limit;this.submitted=0;this.next=0;this.offset=null;this.ready=new Map();this.closed=false;this.error=null;this.padding=0;this.flushing=false;this.finished=false;this.lastOutputSeq=null}
 submit(seq){if(this.closed||this.flushing||seq!==this.submitted||seq>=this.count||this.submitted-this.next>=this.limit)throw Error('encoder input window');this.submitted++;return seq*20000}
 beginFlush(){if(this.closed||this.flushing||this.submitted!==this.count)throw Error('invalid codec flush');this.flushing=true}
 output(timestamp,duration,payload){
  if(this.closed)return false
  if(this.finished)throw Error('codec output after flush')
  if(!Number.isSafeInteger(timestamp)||duration!==20000||!(payload instanceof Uint8Array)||!payload.length)throw Error('unsupported Opus output shape')
  if(this.offset===null){if(timestamp>0||timestamp< -20000)throw Error('unexpected initial codec timestamp');this.offset=timestamp}
  // Chromium emitted a single terminal callback one microsecond before the
  // nominal boundary (259999 for 13 frames, zero initial offset). Only the
  // observed terminal shape and the existing negative-offset shape qualify.
  // The exact terminal boundary was also observed after 100 submitted frames.
  // Never enqueue this extra callback.
  const terminal=this.offset+this.count*20000
  const terminalShape=this.offset===0?(timestamp===terminal-1||timestamp===terminal):this.offset<0&&timestamp===terminal
  if(terminalShape&&this.flushing&&this.submitted===this.count&&this.next+this.ready.size===this.count&&!this.padding){this.padding++;return false}
  const delta=timestamp-this.offset
  // Zero-offset Chromium can report the immediately preceding microsecond.
  // Only a positive frame boundary with this exact residual is normalized.
  const seq=this.offset===0&&delta>0&&delta%20000===19999?(delta+1)/20000:delta/20000
  if(!Number.isInteger(seq)||seq<0||seq<this.next||this.ready.has(seq))throw Error('duplicate or misaligned codec timestamp')
  if(seq>=this.submitted)throw Error('unsubmitted codec timestamp')
  this.ready.set(seq,{generation:this.generation,seq,payload:payload.slice()});this.lastOutputSeq=seq;return true
 }
 take(seq){if(this.closed||seq!==this.next)return null;const p=this.ready.get(seq);if(!p)return null;this.ready.delete(seq);this.next++;return p}
 finish(){if(this.closed)return false;if(!this.flushing||this.finished||this.submitted!==this.count||this.next+this.ready.size!==this.count)throw Error('incomplete codec output');this.finished=true;return true}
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
