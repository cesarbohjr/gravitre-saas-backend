// Experimental only. Media never establishes authority; only authenticated control does.
// Reserve one inbox slot for initial media. Holding is limited to the first window,
// one next generation, and the existing 80ms receiver gap deadline (not a new lifetime).
export class PreauthHolding {
 constructor(inbox,{enabled=true}={}){this.inbox=inbox;this.enabled=enabled;this.held=new Map();this.events=[];this.maxOccupancy=0}
 occupancy(){const n=this.inbox.pending.size+this.held.size;this.maxOccupancy=Math.max(this.maxOccupancy,n);if(n>this.inbox.window)throw Error('shared capacity exceeded');return n}
 log(p,reason,now){this.events.push({g:p?.generation,seq:p?.seq,reason,at:now,epoch:this.inbox.epoch,receiverGeneration:this.inbox.generation,occupancy:this.occupancy()})}
 expire(now){for(const [seq,h] of this.held){if(now-h.at>=this.inbox.deadlineMs){this.held.delete(seq);h.row.reason='held-expired';this.log(h.p,'held-expired',now)}}}
 clear(now,reason='held-cancelled'){for(const h of this.held.values()){h.row.reason=reason;this.log(h.p,reason,now)}this.held.clear()}
 reason(p){const i=this.inbox;if(!p||p.session!==i.session||p.codec!==i.codec)return 'invalid-envelope';if(i.closed||p.generation<=i.retired)return 'retired';if(p.generation!==i.generation)return 'unauthorized-generation';if(p.seq<i.next)return 'late-sequence';if(i.pending.has(p.seq))return 'duplicate';if(p.seq>=i.next+i.window)return 'window-overflow';return 'inbox-rejected'}
 accept(p,now,row,{allowHold=true}={}){
 this.expire(now);const i=this.inbox;
 if(this.enabled&&allowHold&&p&&p.session===i.session&&p.codec===i.codec&&!i.closed&&p.generation===i.generation+1&&p.generation>i.retired&&i.generation===i.retired&&p.seq>0&&p.seq<i.window){
 if(this.held.has(p.seq)){row.reason='held-duplicate';this.log(p,row.reason,now);return false}
 if(this.occupancy()>=i.window-1){row.reason='shared-overflow';this.log(p,row.reason,now);return false}
 this.held.set(p.seq,{p,at:now,row});row.reason='held';this.log(p,'held',now);return false
 }
 if(this.occupancy()>=i.window){row.reason='shared-overflow';this.log(p,row.reason,now);return false}
 const ok=i.accept(p,now);row.accepted=ok;row.reason=ok?'admitted':this.reason(p);this.log(p,row.reason,now);return ok
 }
 // Call only after a validated BEGIN plus sequence zero was accepted on reliable control.
 release(g,now){this.expire(now);if(!this.inbox.current(this.inbox.epoch)||g!==this.inbox.generation)throw Error('release without authority');for(const [seq,h] of [...this.held].sort((a,b)=>a[0]-b[0])){this.held.delete(seq);if(h.p.generation!==g){h.row.reason='held-retired';this.log(h.p,h.row.reason,now);continue}const ok=this.accept(h.p,h.at,h.row,{allowHold:false});h.row.reason=ok?'held-admitted':h.row.reason;h.row.releasedAt=now;this.log(h.p,h.row.reason,now)}}
}
