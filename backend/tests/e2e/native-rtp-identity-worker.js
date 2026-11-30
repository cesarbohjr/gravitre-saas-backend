self.postMessage({stage:'worker-loaded',secureContext:self.isSecureContext,cryptoSubtle:!!self.crypto?.subtle});
// Passive encoded transform; never drops, relabels, or changes encoded bytes.
self.onrtctransform=({transformer})=>{
 self.postMessage({stage:'transform-started'});let count=0;
 const pipe=new TransformStream({async transform(frame,controller){
  const meta=frame.getMetadata(), bytes=frame.data.slice(0);
  // Forward immediately; hash a copy off the forwarding path.
  controller.enqueue(frame);
  if(++count>512){self.postMessage({error:'observer capacity exceeded'});return}
  try{
   const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
   self.postMessage({ssrc:meta.synchronizationSource??null,timestamp:meta.rtpTimestamp??null,sequence:meta.sequenceNumber??null,digest,metadata:meta});
  }catch(e){self.postMessage({error:String(e)})}
 }});
 transformer.readable.pipeThrough(pipe).pipeTo(transformer.writable).catch(e=>self.postMessage({error:String(e)}));
};
