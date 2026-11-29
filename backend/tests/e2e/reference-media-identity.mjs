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
