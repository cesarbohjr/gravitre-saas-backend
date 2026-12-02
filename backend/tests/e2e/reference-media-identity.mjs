// Reference only. Each audio envelope is bound to the authenticated transport
// session by its sender; a generation announcement never relabels old PCM.
export class Receiver {
  constructor(session, limit=12) {
    if(typeof session!=='string'||!session||!Number.isSafeInteger(limit)||limit<1)throw Error('invalid receiver')
    this.session=session; this.limit=limit; this.generation=0; this.retired=0; this.seq=-1; this.queue=[]; this.closed=false
  }
  cut() {
    this.retired=Math.max(this.retired,this.generation);this.queue.length=0
  }
  close(){this.cut();this.closed=true}
  accept(m){
    if(this.closed||!m||m.session!==this.session||!Number.isSafeInteger(m.generation)||m.generation<1)return false
    if(m.type==='begin'){
      if(m.generation!==this.generation+1||m.generation<=this.retired)return false
      this.cut();this.generation=m.generation;this.seq=-1;return true
    }
    if(m.type!=='pcm'||m.generation!==this.generation||m.generation<=this.retired||
       !Number.isSafeInteger(m.seq)||m.seq!==this.seq+1||
       !(m.samples instanceof Float32Array)||m.samples.length!==960||
       !m.samples.every(v=>Number.isFinite(v)&&Math.abs(v)<=1))return false
    if(this.queue.length>=this.limit){this.cut();return false}
    this.seq=m.seq;this.queue.push(m.samples.slice());return true
  }
  pull(){return this.queue.shift()??null}
}

// Versioned reference envelope: 32 ASCII hex session bytes, u32 generation,
// u32 sequence, u16 sample count, u8 type, u8 version; little endian PCM16.
export const HEADER=44
export function encode(m){
  if(!/^[0-9a-f]{32}$/.test(m.session)||!Number.isInteger(m.generation)||m.generation<1||m.generation>0xffffffff)throw Error('identity')
  const media=m.type==='pcm'
  if(!media&&m.type!=='begin')throw Error('type')
  if(media&&(!Number.isInteger(m.seq)||m.seq<0||m.seq>0xffffffff||!(m.samples instanceof Float32Array)||m.samples.length!==960||!m.samples.every(v=>Number.isFinite(v)&&Math.abs(v)<=1)))throw Error('pcm')
  const out=new ArrayBuffer(HEADER+(media?1920:0)),v=new DataView(out)
  for(let i=0;i<32;i++)v.setUint8(i,m.session.charCodeAt(i))
  v.setUint32(32,m.generation,true);v.setUint32(36,media?m.seq:0,true)
  v.setUint16(40,media?960:0,true);v.setUint8(42,media?2:1);v.setUint8(43,1)
  if(media)for(let i=0;i<960;i++)v.setInt16(HEADER+2*i,Math.max(-32768,Math.min(32767,Math.round(m.samples[i]*32768))),true)
  return out
}
export function decode(raw){
  if(!(raw instanceof ArrayBuffer)||raw.byteLength<HEADER)return null
  const v=new DataView(raw),session=String.fromCharCode(...new Uint8Array(raw,0,32)),generation=v.getUint32(32,true),seq=v.getUint32(36,true),count=v.getUint16(40,true),type=v.getUint8(42)
  if(!/^[0-9a-f]{32}$/.test(session)||!generation||v.getUint8(43)!==1)return null
  if(type===1&&count===0&&seq===0&&raw.byteLength===HEADER)return {type:'begin',session,generation}
  if(type!==2||count!==960||raw.byteLength!==HEADER+1920)return null
  const samples=new Float32Array(count)
  for(let i=0;i<count;i++)samples[i]=v.getInt16(HEADER+2*i,true)/32768
  return {type:'pcm',session,generation,seq,samples}
}
// Never enqueue more than the byte budget. Cancellation is checked after
// every asynchronous wait and immediately before send.
export async function boundedSend(channel,bytes,allowed,{limit=8192,timeoutMs=250,wait=ms=>new Promise(r=>setTimeout(r,ms)),now=()=>performance.now()}={}){
  if(bytes.byteLength>limit)return false
  const deadline=now()+timeoutMs
  while(channel.bufferedAmount+bytes.byteLength>limit){
    if(!allowed()||channel.readyState!=='open'||now()>=deadline)return false
    await wait(2)
  }
  if(!allowed()||channel.readyState!=='open')return false
  channel.send(bytes);return true
}
export function playbackSlot(now,next,duration=.02,horizon=.18,lead=.005){
  const at=Math.max(now+lead,next)
  return at+duration-now<=horizon?at:null
}

// On replacement only, reserve one extra frame plus render-quantum margin.
// Do not reapply the startup lead to every packet (that would introduce gaps).
export function generationSlot(now,next,firstReplacement=false){
  return playbackSlot(now,next,.02,.18,firstReplacement?.045:.005)
}

// Pace against a monotonic deadline, never burst to catch up after a stall.
// Sender waiting time is included in the next interval, not added to it.
export function nextMediaDeadline(previous,now,interval=20){
  if(!Number.isFinite(previous)||!Number.isFinite(now)||!Number.isFinite(interval)||interval<=0)throw Error('invalid pacing clock')
  return Math.max(previous+interval,now)
}
export async function paceMedia({count,send,allowed,now=()=>performance.now(),wait=ms=>new Promise(r=>setTimeout(r,ms)),interval=20}){
  let due=now()
  for(let seq=0;seq<count;seq++){
    if(!allowed())return false
    const remaining=due-now()
    if(remaining>0)await wait(remaining)
    if(!allowed())return false
    const started=now()
    if(!await send(seq))return false
    due=nextMediaDeadline(started,now(),interval)
  }
  return true
}
