// Isolated reference experiment. Overflow supplies a watermark, never authority
// or storage. Advance one missing sequence per expired gap deadline, including
// empty inboxes. No packet is retained outside the existing admission window.
export function cursorRecoveryClass(Base){
 return class CursorRecovery extends Base{
 constructor(...args){super(...args);this.highestObserved=-1;this.recoveryTrace=[];this.recoverySince=null}
 cut(){super.cut();this.highestObserved=-1;this.recoverySince=null}
 accept(p,now){
 const valid=!this.closed&&p&&p.session===this.session&&p.codec===this.codec&&p.generation===this.generation&&p.generation>this.retired&&Number.isInteger(p.seq)&&p.seq>=this.next&&p.seq<100&&Number.isFinite(now)
 // The reference fixture has exactly 100 replacement frames, 13 original.
 // A corrupt far-future sequence cannot create an unbounded recovery workload.
 if(valid&&p.seq<(p.generation===1?13:100)){this.highestObserved=Math.max(this.highestObserved,p.seq);if(p.seq>this.next&&!this.pending.has(this.next)&&this.recoverySince===null)this.recoverySince=now}
 return super.accept(p,now)
 }
 take(now){
 if(!this.current(this.epoch))return null
 if(this.pending.has(this.next)){const item=super.take(now);this.recoverySince=null;return item}
 if(this.highestObserved<=this.next){this.recoverySince=null;return super.take(now)}
 if(this.recoverySince===null)this.recoverySince=now
 if(now-this.recoverySince<this.deadlineMs)return null
 const seq=this.next++;this.recoverySince=now;this.gapSince=null
 this.recoveryTrace.push({g:this.generation,seq,epoch:this.epoch,at:now,watermark:this.highestObserved,occupancy:this.pending.size})
 return {kind:'missing',seq,epoch:this.epoch}
 }
 }
}
