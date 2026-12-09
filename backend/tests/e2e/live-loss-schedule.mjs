// Deterministic receiver-ingress impairment, indexed by generation/source index.
export function impairment(profile,repeat,g,index){
 let n=(Math.imul(repeat+31,0x9e3779b1)^Math.imul(g+7,0x85ebca6b)^Math.imul(index+1,0xc2b2ae35))>>>0;
 n^=n>>>16;n=Math.imul(n,0x7feb352d)>>>0;n^=n>>>15;n=Math.imul(n,0x846ca68b)>>>0;n=(n^(n>>>16))>>>0;
 return {drop:n%10000<300,delay:profile==='combined'?70+((n>>>14)%61):0}
}
