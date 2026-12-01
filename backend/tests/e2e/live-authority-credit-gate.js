// Isolated worklet: the trusted control port establishes generation authority.
// Untagged native RTP input is NEVER relabeled or admitted by this processor.
class AuthorityGate extends AudioWorkletProcessor{
 constructor(){super();this.session=null;this.g=0;this.retired=0;this.queue=[];this.seq=-1;this.offset=0;this.lastRendered=-1;this.firstRendered=-1;this.port.onmessage=({data:m})=>this.receive(m)}
 event(type,m){this.port.postMessage({type,generation:m?.generation,seq:m?.seq,frame:currentFrame,depth:this.queue.length})}
 receive(m){
 if(m?.type==='init'&&this.session===null&&/^[a-f0-9]{32}$/.test(m.session)){this.session=m.session;return}
 if(!this.session||m?.session!==this.session){this.event('reject',m);return}
 if(m.type==='cut'&&m.generation===this.g&&this.g>this.retired){this.retired=this.g;this.queue=[];this.offset=0;this.port.postMessage({type:'cessation',generation:this.g,frame:currentFrame,lastRenderedFrame:this.lastRendered,firstRenderedFrame:this.firstRendered});this.event('cut',m);return}
 if(m.type==='begin'&&m.generation===this.g+1&&this.g===this.retired){this.g=m.generation;this.seq=-1;this.lastRendered=-1;this.firstRendered=-1;this.event('begin',m);return}
 if(m.type!=='pcm'||m.generation!==this.g||this.g<=this.retired||!Number.isInteger(m.seq)||m.seq!==this.seq+1||!(m.samples instanceof Float32Array)||m.samples.length!==960||!m.samples.every(x=>Number.isFinite(x)&&Math.abs(x)<=1)||this.queue.length>=8){this.event('reject',m);return}
 this.seq=m.seq;this.queue.push({samples:m.samples,seq:m.seq,concealed:m.concealed===true});this.event('admit',m)
 }
 process(_inputs,outputs){const out=outputs[0]?.[0];if(!out)return true;out.fill(0);for(let i=0;i<out.length&&this.queue.length;i++){out[i]=this.queue[0].samples[this.offset++];const frame=currentFrame+i;if(this.firstRendered<0){this.firstRendered=frame;this.port.postMessage({type:'first-sample',generation:this.g,frame})}this.lastRendered=frame;if(this.offset===960){const done=this.queue.shift();this.offset=0;this.port.postMessage({type:'rendered',generation:this.g,seq:done.seq,frame:currentFrame+i,concealed:done.concealed,depth:this.queue.length})}}if(currentFrame%512===0)this.port.postMessage({type:'horizon',generation:this.g,frame:currentFrame+out.length,remainingFrames:this.queue.length*960-this.offset});return true}
}
registerProcessor('authority-gate',AuthorityGate)
