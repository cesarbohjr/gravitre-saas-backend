// Isolated fixture receiver: independently age absent predecessors on actual
// higher sequence evidence. Never retain overflow payloads or grant authority.
export function concurrentDeadlineClass(Base){
 return class ConcurrentDeadline extends Base{
 constructor(...args){super(...args);this.deadlines=new Map();this.recoveryTrace=[];this.expiredTrace=[];this.maxDeadlineCount=0}
 cut(){super.cut();this.deadlines.clear()}
 valid(p,now){return !this.closed&&p&&p.session===this.session&&p.codec===this.codec&&p.generation===this.generation&&p.generation>this.retired&&Number.isInteger(p.seq)&&p.seq>=this.next&&p.seq<(p.generation===1?13:100)&&Number.isFinite(now)}
 observe(p,now){if(!this.valid(p,now))return false;for(let s=this.next;s<p.seq;s++){if(!this.pending.has(s)&&!this.deadlines.has(s))this.deadlines.set(s,now)}this.maxDeadlineCount=Math.max(this.maxDeadlineCount,this.deadlines.size);return true}
 accept(p,now){if(!this.observe(p,now))return false;const since=this.deadlines.get(p.seq);if(since!==undefined&&now-since>=this.deadlineMs&&!this.pending.has(p.seq)){this.expiredTrace.push({g:this.generation,seq:p.seq,epoch:this.epoch,at:now,since});return false}const ok=super.accept(p,now);if(ok)this.deadlines.delete(p.seq);return ok}
 take(now){if(!this.current(this.epoch))return null;if(this.pending.has(this.next)){const seq=this.next,item=super.take(now);this.deadlines.delete(seq);return item}const since=this.deadlines.get(this.next);if(since===undefined||now-since<this.deadlineMs)return null;const seq=this.next++;this.deadlines.delete(seq);this.gapSince=null;this.recoveryTrace.push({g:this.generation,seq,epoch:this.epoch,at:now,since,ageMs:now-since,occupancy:this.pending.size});return {kind:'missing',seq,epoch:this.epoch}}
 }
}
