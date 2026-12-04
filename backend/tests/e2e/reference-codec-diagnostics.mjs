// Reference-only diagnostics. All durations use the same browser monotonic clock.
export function summarizePackets(sender,receiver){
 const sent=new Map(sender.filter(x=>x.ok).map(x=>[x.g+':'+x.seq,x]))
 const seen=new Map(), delivery=[], gaps=[], decode=[], encode=[], wait=[]
 for(const s of sent.values()){if(Number.isFinite(s.encodeMs))encode.push(s.encodeMs);if(Number.isFinite(s.waitMs))wait.push(s.waitMs)}
 for(const x of receiver){
  const key=x.g+':'+x.seq
  if(seen.has(key))continue
  seen.set(key,x)
  const s=sent.get(key)
  if(s&&Number.isFinite(x.arrived)&&Number.isFinite(s.sentAt))delivery.push(x.arrived-s.sentAt)
  if(Number.isFinite(x.decodeMs))decode.push(x.decodeMs)
 }
 for(const g of new Set(receiver.map(x=>x.g))){
  const rows=[...seen.values()].filter(x=>x.g===g).sort((a,b)=>a.arrived-b.arrived)
  for(let i=1;i<rows.length;i++)gaps.push(rows[i].arrived-rows[i-1].arrived)
 }
 const stats=xs=>{const a=xs.filter(Number.isFinite).sort((a,b)=>a-b);return {n:a.length,p50:a.length?a[Math.ceil(a.length*.5)-1]:null,p95:a.length?a[Math.ceil(a.length*.95)-1]:null,max:a.length?a.at(-1):null}}
 return {encodeMs:stats(encode),senderWaitMs:stats(wait),deliveryMs:stats(delivery),arrivalGapMs:stats(gaps),decodeMs:stats(decode),sent:sent.size,received:seen.size,unobserved:[...sent.keys()].filter(k=>!seen.has(k)).length}
}
export function selectRTCStats(report){
 const allowed=new Set(['transport','candidate-pair','data-channel','sctp-transport'])
 const keys=['id','type','timestamp','state','selected','nominated','bytesSent','bytesReceived','packetsSent','packetsReceived','currentRoundTripTime','totalRoundTripTime','availableOutgoingBitrate','availableIncomingBitrate','requestsSent','responsesReceived','messagesSent','messagesReceived','dataChannelIdentifier','label','protocol','dtlsState','selectedCandidatePairId','smoothedRoundTripTime','congestionWindow','receiverWindow','unackData','packetsRetransmitted','bytesRetransmitted']
 return [...report.values()].filter(x=>allowed.has(x.type)).map(x=>Object.fromEntries(keys.filter(k=>['string','number','boolean'].includes(typeof x[k])).map(k=>[k,x[k]])))
}
