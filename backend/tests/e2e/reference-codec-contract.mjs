// Isolated reference: identity accompanies every encoded packet. Control is
// reliable; unordered media cannot establish a generation by itself.
export const modes=[{id:'pcm-ordered',codec:'pcm',ordered:true},{id:'opus-ordered',codec:'opus',ordered:true},{id:'pcm-deadline',codec:'pcm',ordered:false},{id:'opus-deadline',codec:'opus',ordered:false}]
export function mediaOptions(mode){return mode.ordered?{ordered:true}:{ordered:false,maxPacketLifeTime:120}}
export function wrap(session,generation,seq,payload,codec){
 if(!/^[a-f0-9]{32}$/.test(session)||!Number.isInteger(generation)||generation<1||generation>0xffffffff||!Number.isInteger(seq)||seq<0||seq>0xffffffff||!(payload instanceof Uint8Array)||!['pcm','opus'].includes(codec)||payload.length<1||payload.length>1920||(codec==='pcm'&&payload.length!==1920))throw Error('invalid media')
 const a=new Uint8Array(44+payload.length),v=new DataView(a.buffer)
 for(let i=0;i<32;i++)a[i]=session.charCodeAt(i)
 v.setUint32(32,generation,true);v.setUint32(36,seq,true);v.setUint16(40,payload.length,true);a[42]=codec==='opus'?2:1;a[43]=2;a.set(payload,44);return a.buffer
}
export function unwrap(raw){
 if(!(raw instanceof ArrayBuffer)||raw.byteLength<45||raw.byteLength>1964)return null
 const a=new Uint8Array(raw),v=new DataView(raw),session=String.fromCharCode(...a.slice(0,32)),generation=v.getUint32(32,true),seq=v.getUint32(36,true),len=v.getUint16(40,true),codec=a[42]===1?'pcm':a[42]===2?'opus':null
 if(!/^[a-f0-9]{32}$/.test(session)||!generation||!codec||a[43]!==2||len!==a.length-44||(codec==='pcm'&&len!==1920))return null
 return {session,generation,seq,codec,payload:a.slice(44)}
}
export class GenerationInbox{
 constructor(session,codec,{window=8,deadlineMs=80}={}){this.session=session;this.codec=codec;this.window=window;this.deadlineMs=deadlineMs;this.generation=0;this.retired=0;this.next=0;this.pending=new Map();this.epoch=0;this.gapSince=null;this.closed=false}
 cut(){this.retired=Math.max(this.retired,this.generation);this.pending.clear();this.epoch++;this.gapSince=null}
 close(){this.cut();this.closed=true}
 begin(g){if(this.closed||g!==this.generation+1||g<=this.retired)return false;this.cut();this.generation=g;this.next=0;return true}
 accept(m,now){if(this.closed||!m||m.session!==this.session||m.codec!==this.codec||m.generation!==this.generation||m.generation<=this.retired||!Number.isInteger(m.seq)||m.seq<this.next||m.seq>=this.next+this.window||this.pending.has(m.seq)||!Number.isFinite(now))return false;this.pending.set(m.seq,{m,now});return true}
 take(now){if(this.closed||this.generation<=this.retired)return null;const e=this.pending.get(this.next);if(e){this.pending.delete(this.next++);this.gapSince=null;return {kind:'packet',packet:e.m,epoch:this.epoch}}if(!this.pending.size){this.gapSince=null;return null}if(this.gapSince===null)this.gapSince=now;if(now-this.gapSince<this.deadlineMs)return null;return {kind:'missing',seq:this.next++,epoch:this.epoch}}
 current(epoch){return !this.closed&&this.generation>this.retired&&epoch===this.epoch}
}
export class DecodeFence{
 constructor(inbox,factory){this.inbox=inbox;this.factory=factory;this.decoder=null;this.epoch=-1}
 retire(){this.decoder?.close();this.decoder=null;this.epoch=-1}
 async decode(item){if(item.kind!=='packet'||!this.inbox.current(item.epoch))return null;if(this.epoch!==item.epoch){this.retire();this.decoder=this.factory();this.epoch=item.epoch}const d=this.decoder;let samples;try{samples=await d.decode(item.packet)}catch(e){if(!this.inbox.current(item.epoch)||d!==this.decoder)return null;throw e}return this.inbox.current(item.epoch)&&d===this.decoder?samples:null}
}
