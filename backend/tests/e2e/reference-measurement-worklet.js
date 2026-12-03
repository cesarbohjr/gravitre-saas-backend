// Passive analysis only. Outputs remain silent; native HTML audio owns playout.
class ReferenceMeasurement extends AudioWorkletProcessor {
  constructor(){super();this.buf=new Float32Array(Math.round(sampleRate*.01));this.i=0;this.start=0}
  process(inputs){
    const x=inputs[0]?.[0];if(!x)return true
    for(let k=0;k<x.length;k++){
      if(!this.i)this.start=currentFrame+k
      this.buf[this.i++]=x[k]
      if(this.i===this.buf.length){
        const energy=hz=>{let re=0,im=0,n=0;for(let i=0;i<this.buf.length;i++){const w=.5-.5*Math.cos(2*Math.PI*i/(this.buf.length-1));const a=2*Math.PI*hz*i/sampleRate;re+=this.buf[i]*w*Math.cos(a);im+=this.buf[i]*w*Math.sin(a);n+=w}return 2*Math.hypot(re,im)/n}
        let sum=0,peak=0
        for(const v of this.buf){sum+=v*v;peak=Math.max(peak,Math.abs(v))}
        this.port.postMessage({startFrame:this.start,endFrameExclusive:this.start+this.buf.length,sampleRate,rms:Math.sqrt(sum/this.buf.length),peak,startMs:1000*this.start/sampleRate,endMs:1000*(this.start+this.buf.length)/sampleRate,oldEnergy:energy(1100),newEnergy:energy(1700)})
        this.i=0
      }
    }
    return true
  }
}
registerProcessor('reference-measurement',ReferenceMeasurement)

// Synthetic-only simultaneous observation. Both inputs are binned on the
// absolute AudioContext frame lattice; no callback clock or PCM leaves it.
class ReferencePairedMeasurement extends AudioWorkletProcessor {
  constructor() {
    super()
    this.width = Math.round(sampleRate*.005)
    this.buf = [new Float32Array(this.width), new Float32Array(this.width)]
    this.rows = []
    this.start = -1
    this.next = -1
    this.complete = true
    this.truncated = false
    this.basis = [1100,1700].map(hz => {
      const c=[],s=[]
      let norm=0
      for(let i=0;i<this.width;i++){
        const w=.5-.5*Math.cos(2*Math.PI*i/(this.width-1)), a=2*Math.PI*hz*i/sampleRate
        c.push(w*Math.cos(a));s.push(w*Math.sin(a));norm+=w
      }
      return {c,s,norm}
    })
    this.port.onmessage=({data})=>{
      if(data==='snapshot')this.port.postMessage({sampleRate,width:this.width,complete:this.complete,truncated:this.truncated,rows:this.rows})
    }
  }
  measure(x){
    const tones=this.basis.map(({c,s,norm})=>{
      let re=0,im=0
      for(let i=0;i<x.length;i++){re+=x[i]*c[i];im+=x[i]*s[i]}
      return 2*Math.hypot(re,im)/norm
    })
    let sq=0
    for(const v of x)sq+=v*v
    return {oldEnergy:tones[0],newEnergy:tones[1],rms:Math.sqrt(sq/x.length)}
  }
  process(inputs,outputs){
    const n=outputs[0]?.[0]?.length
    if(!n)return true
    const pre=inputs[0]?.[0],post=inputs[1]?.[0]
    if(!pre||!post||pre.length!==n||post.length!==n){
      if(this.rows.length||this.start>=0)this.complete=false
      this.start=-1;this.next=-1
      return true
    }
    if(this.next>=0&&this.next!==currentFrame){this.complete=false;this.start=-1}
    this.next=currentFrame+n
    for(let k=0;k<n;k++){
      const frame=currentFrame+k,i=frame%this.width
      if(i===0)this.start=frame
      if(this.start<0)continue
      this.buf[0][i]=pre[k];this.buf[1][i]=post[k]
      if(i===this.width-1){
        if(this.rows.length>=1600)this.truncated=true
        else this.rows.push({startFrame:this.start,endFrameExclusive:frame+1,pre:this.measure(this.buf[0]),post:this.measure(this.buf[1])})
        this.start=-1
      }
    }
    return true
  }
}
registerProcessor('reference-paired-measurement',ReferencePairedMeasurement)

// Synthetic RTC fixture: one render callback observes every passive tap on
// the same explicitly armed clock interval. Never pad over a missing frame.
class ReferenceAlignedMeasurement extends AudioWorkletProcessor {
  constructor(options) {
    super()
    const {startFrame, taps, tonePairs = Array.from({length: taps}, () => [1100, 1700])} = options.processorOptions
    this.width = Math.round(sampleRate * .01)
    if (!Number.isSafeInteger(startFrame) || startFrame < 0 ||
        startFrame % this.width !== 0 || ![2, 3].includes(taps) ||
        !Array.isArray(tonePairs) || tonePairs.length !== taps || tonePairs.some(pair =>
          !Array.isArray(pair) || pair.length !== 2 || pair[0] === pair[1] ||
          pair.some(hz => !Number.isFinite(hz) || hz <= 0 || hz >= sampleRate / 2))) {
      throw new Error('Invalid aligned measurement start')
    }
    this.startFrame = startFrame
    this.nextFrame = startFrame
    this.failed = false
    this.buffers = Array.from({length: taps}, () => new Float32Array(this.width))
    this.basis = tonePairs.map(pair => pair.map(hz => {
      const cos = new Float64Array(this.width), sin = new Float64Array(this.width)
      let norm = 0
      for (let i = 0; i < this.width; i++) {
        const w = .5 - .5 * Math.cos(2 * Math.PI * i / (this.width - 1))
        const a = 2 * Math.PI * hz * i / sampleRate
        cos[i] = w * Math.cos(a)
        sin[i] = w * Math.sin(a)
        norm += w
      }
      return {cos, sin, norm}
    }))
  }
  fail(reason, actualFrame) {
    this.failed = true
    this.port.postMessage({type: 'clock-error', reason, expectedFrame: this.nextFrame, actualFrame})
    return true
  }
  measure(buf, frame, tap) {
    const [oldEnergy, newEnergy] = this.basis[tap].map(({cos, sin, norm}) => {
      let re = 0, im = 0
      for (let i = 0; i < buf.length; i++) { re += buf[i] * cos[i]; im += buf[i] * sin[i] }
      return 2 * Math.hypot(re, im) / norm
    })
    let sum = 0, peak = 0
    for (const value of buf) { sum += value * value; peak = Math.max(peak, Math.abs(value)) }
    return {startFrame: frame - this.width + 1, endFrameExclusive: frame + 1,
      sampleRate, rms: Math.sqrt(sum / this.width), peak, oldEnergy, newEnergy}
  }
  process(inputs, outputs) {
    if (this.failed) return true
    const n = outputs[0]?.[0]?.length
    if (!n) return currentFrame < this.startFrame || this.fail('render quantum absent', currentFrame)
    if (currentFrame + n <= this.startFrame) return true
    const offset = Math.max(0, this.startFrame - currentFrame)
    const first = currentFrame + offset
    if (first !== this.nextFrame) return this.fail('missing render frames', first)
    const taps = this.buffers.map((_, i) => inputs[i]?.[0])
    if (taps.some(tap => !tap || tap.length !== n)) return this.fail('tap input absent', first)
    for (let k = offset; k < n; k++) {
      const frame = currentFrame + k, i = frame % this.width
      for (let t = 0; t < taps.length; t++) this.buffers[t][i] = taps[t][k]
      if (i === this.width - 1) this.port.postMessage({
        type: 'aligned-bin', rows: this.buffers.map((buf, tap) => this.measure(buf, frame, tap)),
      })
    }
    this.nextFrame = currentFrame + n
    return true
  }
}
registerProcessor('reference-aligned-measurement', ReferenceAlignedMeasurement)
