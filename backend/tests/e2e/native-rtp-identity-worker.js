self.postMessage({stage:'worker-loaded',secureContext:self.isSecureContext,cryptoSubtle:!!self.crypto?.subtle});
let received=0,emitted=0,failed=0,sealed=false;
const pending=new Set();
self.onmessage=async({data:m})=>{
 if(m?.type!=='capture-barrier')return;
 if(m.seal)sealed=true;
 while(pending.size)await Promise.allSettled([...pending]);
 self.postMessage({stage:'capture-barrier',id:m.id,received,emitted,failed,sealed});
};
self.onrtctransform=({transformer})=>{
 self.postMessage({stage:'transform-started'});
 const includePayload=transformer.options?.capturePayload===true;
 const pipe=new TransformStream({async transform(frame,controller){
  const ordinal=++received,late=sealed;
  let meta,bytes;
  try{meta=frame.getMetadata();bytes=frame.data.slice(0)}
  catch(e){failed++;self.postMessage({error:String(e),ordinal});controller.enqueue(frame);return}
  controller.enqueue(frame);
  if(ordinal>512){failed++;self.postMessage({error:'observer capacity exceeded',ordinal});return}
  const job=(async()=>{
   try{
    const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
    const row={ssrc:meta.synchronizationSource??null,timestamp:meta.rtpTimestamp??null,sequence:meta.sequenceNumber??null,digest,metadata:meta,ordinal,late};
    if(includePayload)row.payload=Array.from(new Uint8Array(bytes));
    emitted++;self.postMessage(row);
   }catch(e){failed++;self.postMessage({error:String(e),ordinal})}
  })();
  pending.add(job);try{await job}finally{pending.delete(job)}
 }});
 transformer.readable.pipeThrough(pipe).pipeTo(transformer.writable).catch(e=>{if(!sealed)self.postMessage({error:String(e)})});
};
