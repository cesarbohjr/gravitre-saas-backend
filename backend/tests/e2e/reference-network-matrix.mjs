// Reference-only network profiles. Delays are one-way netem egress settings,
// not claims about measured RTT. Loss is IP packet loss, not PCM deletion.
export const profiles=[
 {id:'clean',delay:0,jitter:0,loss:0,rate:0},
 ...[50,100,200].map(delay=>({id:'delay-'+delay,delay,jitter:0,loss:0,rate:0})),
 ...[10,30,50].map(jitter=>({id:'jitter-'+jitter,delay:100,jitter,loss:0,rate:0})),
 ...[1,3,5].map(loss=>({id:'loss-'+loss,delay:0,jitter:0,loss,rate:0})),
 ...[1024,768,512].map(rate=>({id:'rate-'+rate,delay:50,jitter:10,loss:0,rate})),
 {id:'combined',delay:100,jitter:30,loss:3,rate:1024}
]
export function netemArgs(p){
 if(!profiles.some(x=>Object.keys(x).every(k=>x[k]===p[k])))throw Error('unregistered profile')
 return ['limit','1000',...(p.delay?['delay',p.delay+'ms',...(p.jitter?[p.jitter+'ms']:[])]:[]),...(p.loss?['loss',p.loss+'%']:[]),...(p.rate?['rate',p.rate+'kbit']:[])]
}
