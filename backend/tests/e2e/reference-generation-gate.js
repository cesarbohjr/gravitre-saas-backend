// Synthetic reference only: acoustic marker identity is not a production
// speech generation protocol. Never load in production playback.
class ReferenceGenerationGate extends AudioWorkletProcessor {
  constructor(options){
    super()
    this.frameAudit=options?.processorOptions?.frameAudit===true?{rows:[],truncated:false,pending:null}:null
    this.generation=1
    this.cut=false
    // Initial reply has no classification delay. After a cut, classify 5 ms
    // windows at 48 kHz before releasing any samples from that window.
    this.size=Math.round(sampleRate*.005)
    this.pending=new Float32Array(this.size)
    this.ready=new Float32Array(this.size)
    this.index=0
    this.diagnosticsCount=0
    this.windowCounts={preRelease:{silence:0,oldOnly:0,mixed:0,ambiguous:0,valid:0,recovered:0},postRelease:{silence:0,oldOnly:0,mixed:0,ambiguous:0,valid:0,recovered:0}}
    this.renderStats={initialFrames:0,recoveryFrames:0,callbacks:0,frameDiscontinuities:0,classifiedWindows:0,subwindowFits:0}
    this.lastEnd=null
    // Precompute matrices before the first interruption, avoiding allocation
    // and matrix inversion in the release-critical render callback.
    this.classify()
    this.classify(0,Math.floor(this.size/2))
    this.classify(0,this.size-Math.floor(this.size/2))
    this.port.onmessage=({data:m})=>{
      if(m?.type==='snapshot'){
        this.port.postMessage({type:'diagnosticSnapshot',windowCounts:this.windowCounts,renderStats:this.renderStats,diagnosticsCount:this.diagnosticsCount,...(this.frameAudit?{frameAudit:{rows:this.frameAudit.rows,truncated:this.frameAudit.truncated,renderedThroughFrame:this.lastEnd}}:{})})
        return
      }
      if(m?.type!=='cut'||!Number.isSafeInteger(m.generation)||m.generation!==this.generation+1)return
      this.generation=m.generation
      this.cut=true
      if(this.frameAudit)this.frameAudit.pending=null
      this.pending.fill(0);this.ready.fill(0);this.index=0
      this.port.postMessage({type:'cut',generation:this.generation,frame:currentFrame})
    }
  }
  // Joint least-squares projection removes short-window leakage between
  // the two known fixture tones. Solve the four basis coefficients together.
  // Basis and inverse are cached, not recomputed on the audio thread.
  classify(offset=0,n=this.size){
    // Independent fit at each supported window length. Cache the matrices.
    this.fits??=new Map()
    if(!this.fits.has(n)){
      const basis=[1100,1700].flatMap(hz=>[Float64Array.from({length:n},(_,i)=>Math.cos(2*Math.PI*hz*i/sampleRate)),Float64Array.from({length:n},(_,i)=>Math.sin(2*Math.PI*hz*i/sampleRate))])
      const a=basis.map((x,i)=>[...basis.map(y=>x.reduce((s,v,j)=>s+v*y[j],0)),...Array.from({length:4},(_,j)=>Number(i===j))])
      for(let i=0;i<4;i++){
        const pivot=a[i][i]
        for(let j=0;j<8;j++)a[i][j]/=pivot
        for(let k=0;k<4;k++)if(k!==i){const v=a[k][i];for(let j=0;j<8;j++)a[k][j]-=v*a[i][j]}
      }
      this.fits.set(n,{basis,inverse:a.map(r=>r.slice(4)),rhs:new Float64Array(4),coefficients:new Float64Array(4)})
    }
    const {basis,inverse,rhs,coefficients}=this.fits.get(n)
    for(let i=0;i<4;i++){let v=0;for(let j=0;j<n;j++)v+=basis[i][j]*this.pending[offset+j];rhs[i]=v}
    for(let i=0;i<4;i++){let v=0;for(let j=0;j<4;j++)v+=inverse[i][j]*rhs[j];coefficients[i]=v}
    const [a,b,c,d]=coefficients
    let residual=0
    for(let i=0;i<n;i++){
      const e=this.pending[offset+i]-a*basis[0][i]-b*basis[1][i]-c*basis[2][i]-d*basis[3][i]
      residual+=e*e
    }
    const old=Math.hypot(a,b),next=Math.hypot(c,d),error=Math.sqrt(residual/n)
    return {old,next,error,eligible:next>.015&&old<=.005&&error<=.02}
  }
  selectWindow(frame){
    this.ready.fill(0)
    if(this.generation!==2)return false
    this.renderStats.classifiedWindows++
    const phase=this.cut?'preRelease':'postRelease'
    const counts=this.windowCounts[phase]
    const full=this.classify()
    let peak=0
    for(let i=0;i<this.size;i++)peak=Math.max(peak,Math.abs(this.pending[i]))
    const reason=full.eligible?'valid':peak<=.005?'silence':full.old>.005?(full.next>.015?'mixed':'oldOnly'):'ambiguous'
    counts[reason]++
    if(full.eligible){this.ready.set(this.pending);return true}
    // A demonstrably quiet block after release needs no second fit.
    // Keep output zero rather than passing any unidentified waveform.
    if(reason==='silence')return false
    // Never rescue a window with detected old-generation energy. For a
    // clean-identity but distorted window, independently validate both
    // subwindows with the SAME bounds; never synthesize or interpolate PCM.
    let halves=[],accepted=0
    if(full.old<=.005&&full.next>.015){
      const half=Math.floor(this.size/2)
      for(const [offset,length] of [[0,half],[half,this.size-half]]){
        this.renderStats.subwindowFits++
        const fit=this.classify(offset,length)
        halves.push(fit)
        if(fit.eligible){this.ready.set(this.pending.subarray(offset,offset+length),offset);accepted+=length}
      }
    }
    if(accepted>0)counts.recovered++
    // Hold a diagnostic until the delayed output window has actually rendered.
    // No audio samples leave this worklet. Clean or quiet windows need no row.
    if(this.frameAudit){
      this.frameAudit.pending={generation:this.generation,phase,reason,
        inputStartFrame:frame-this.size+1,inputEndFrameExclusive:frame+1,
        outputStartFrame:frame+1,old:full.old,next:full.next,
        admittedMask:halves.reduce((mask,fit,i)=>fit.eligible?mask|(1<<i):mask,0)}
    }
    // Bounded synthetic-only diagnostics, separate from lifecycle events.
    if(this.diagnosticsCount<1000){
      this.diagnosticsCount++
      this.port.postMessage({type:'classification',generation:this.generation,frame,phase,reason,peak,full,halves,accepted})
    }
    return accepted>0
  }
  process(inputs,outputs){
    const out=outputs[0]?.[0],x=inputs[0]?.[0]
    if(!out)return true
    this.renderStats.callbacks++
    if(this.lastEnd!==null&&currentFrame!==this.lastEnd)this.renderStats.frameDiscontinuities++
    this.lastEnd=currentFrame+out.length
    if(this.generation===1&&!this.cut){
      this.renderStats.initialFrames+=out.length
      if(x)out.set(x);else out.fill(0)
      return true
    }
    this.renderStats.recoveryFrames+=out.length
    for(let k=0;k<out.length;k++){
      out[k]=this.ready[this.index]
      this.pending[this.index++]=x?.[k]??0
      if(this.index===this.size){
        if(this.frameAudit?.pending){
          const end=currentFrame+k+1, row=this.frameAudit.pending
          if(this.frameAudit.rows.length>=128 || end!==row.outputStartFrame+this.size){
            this.frameAudit.truncated=true
          }else this.frameAudit.rows.push({...row,outputEndFrameExclusive:end})
          this.frameAudit.pending=null
        }
        const eligible=this.selectWindow(currentFrame+k)
        if(eligible&&this.cut){
          this.cut=false
          this.port.postMessage({type:'release',generation:this.generation,frame:currentFrame+k})
        }
        this.index=0
      }
    }
    return true
  }
}
registerProcessor('reference-generation-gate',ReferenceGenerationGate)
