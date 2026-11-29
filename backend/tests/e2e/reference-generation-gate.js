// Synthetic reference only: acoustic marker identity is not a production
// speech generation protocol. Never load in production playback.
class ReferenceGenerationGate extends AudioWorkletProcessor {
  constructor(){
    super()
    this.generation=1
    this.cut=false
    // Initial reply has no classification delay. After a cut, classify 5 ms
    // windows at 48 kHz before releasing any samples from that window.
    this.size=Math.round(sampleRate*.005)
    this.pending=new Float32Array(this.size)
    this.ready=new Float32Array(this.size)
    this.index=0
    this.port.onmessage=({data:m})=>{
      if(m?.type!=='cut'||!Number.isSafeInteger(m.generation)||m.generation!==this.generation+1)return
      this.generation=m.generation
      this.cut=true
      this.pending.fill(0);this.ready.fill(0);this.index=0
      this.port.postMessage({type:'cut',generation:this.generation,frame:currentFrame})
    }
  }
  // Joint least-squares projection removes short-window leakage between
  // the two known fixture tones. Solve the four basis coefficients together.
  // Basis and inverse are cached, not recomputed on the audio thread.
  classify(){
    if(!this.basis){
      const n=this.size
      this.basis=[1100,1700].flatMap(hz=>[Float64Array.from({length:n},(_,i)=>Math.cos(2*Math.PI*hz*i/sampleRate)),Float64Array.from({length:n},(_,i)=>Math.sin(2*Math.PI*hz*i/sampleRate))])
      const a=this.basis.map((x,i)=>[...this.basis.map(y=>x.reduce((s,v,j)=>s+v*y[j],0)),...Array.from({length:4},(_,j)=>Number(i===j))])
      for(let i=0;i<4;i++){
        const pivot=a[i][i]
        for(let j=0;j<8;j++)a[i][j]/=pivot
        for(let k=0;k<4;k++)if(k!==i){const v=a[k][i];for(let j=0;j<8;j++)a[k][j]-=v*a[i][j]}
      }
      this.inverse=a.map(r=>r.slice(4))
      this.rhs=new Float64Array(4)
      this.coefficients=new Float64Array(4)
    }
    for(let i=0;i<4;i++){let v=0;for(let j=0;j<this.size;j++)v+=this.basis[i][j]*this.pending[j];this.rhs[i]=v}
    for(let i=0;i<4;i++){let v=0;for(let j=0;j<4;j++)v+=this.inverse[i][j]*this.rhs[j];this.coefficients[i]=v}
    const [a,b,c,d]=this.coefficients
    let residual=0
    for(let i=0;i<this.size;i++){
      const e=this.pending[i]-a*this.basis[0][i]-b*this.basis[1][i]-c*this.basis[2][i]-d*this.basis[3][i]
      residual+=e*e
    }
    const old=Math.hypot(a,b),next=Math.hypot(c,d),error=Math.sqrt(residual/this.size)
    // Fail closed on mixed or ambiguous audio, including low-energy old
    // components that a simple new-tone dominance ratio would pass.
    return next>.015&&old<=.005&&error<=.02
  }
  process(inputs,outputs){
    const out=outputs[0]?.[0],x=inputs[0]?.[0]
    if(!out)return true
    if(this.generation===1&&!this.cut){
      if(x)out.set(x);else out.fill(0)
      return true
    }
    for(let k=0;k<out.length;k++){
      out[k]=this.ready[this.index]
      this.pending[this.index++]=x?.[k]??0
      if(this.index===this.size){
        const eligible=this.generation===2&&this.classify()
        if(eligible&&this.cut){
          this.cut=false
          this.port.postMessage({type:'release',generation:this.generation,frame:currentFrame+k})
        }
        if(eligible)this.ready.set(this.pending)
        else this.ready.fill(0)
        this.index=0
      }
    }
    return true
  }
}
registerProcessor('reference-generation-gate',ReferenceGenerationGate)
