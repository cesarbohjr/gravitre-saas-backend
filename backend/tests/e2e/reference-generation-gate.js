// Isolated synthetic reference only. Tone identity is NOT a speech-generation
// protocol. Never load this processor in the production voice client.
class ReferenceGenerationGate extends AudioWorkletProcessor {
  constructor(){
    super()
    this.generation=1
    this.cut=false
    this.pending=new Float32Array(480)
    this.ready=new Float32Array(480)
    this.index=0
    this.port.onmessage=({data:m})=>{
      if(m?.type!=='cut'||!Number.isSafeInteger(m.generation)||m.generation!==this.generation+1)return
      this.generation=m.generation
      this.cut=true
      this.pending.fill(0);this.ready.fill(0);this.index=0
      this.port.postMessage({type:'cut',generation:this.generation,frame:currentFrame})
    }
  }
  energy(hz){
    let re=0,im=0
    for(let i=0;i<480;i++){
      const a=2*Math.PI*hz*i/sampleRate
      re+=this.pending[i]*Math.cos(a);im+=this.pending[i]*Math.sin(a)
    }
    return 2*Math.hypot(re,im)/480
  }
  process(inputs,outputs){
    const out=outputs[0]?.[0],x=inputs[0]?.[0]
    if(!out)return true
    for(let k=0;k<out.length;k++){
      out[k]=this.ready[this.index]
      this.pending[this.index++]=x?.[k]??0
      if(this.index===480){
        // Only the fixture's generation-specific marker can release the gate.
        // Retain the first qualifying block instead of clipping it.
        if(this.generation===2){
          const next=this.energy(1700),old=this.energy(1100)
          const eligible=next>.015&&next>2*old
          if(eligible&&this.cut){
            this.cut=false
            this.port.postMessage({type:'release',generation:this.generation,frame:currentFrame+k})
          }
          // Keep rejecting old or mixed blocks even after release.
          if(eligible||(!this.cut&&next<=.015&&old<=.015))this.ready.set(this.pending)
          else this.ready.fill(0)
        }else if(this.generation===1&&!this.cut)this.ready.set(this.pending)
        else this.ready.fill(0) // unknown later generation: fail closed
        this.index=0
      }
    }
    return true
  }
}
registerProcessor('reference-generation-gate',ReferenceGenerationGate)
