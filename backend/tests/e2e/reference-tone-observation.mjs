// Shared synthetic reference measurement, not a speech detector.
// Keep the native callback's pre-existing Hann amplitude and qualification.
export const REFERENCE_CALLBACK_FRAMES = 1024
export function referenceToneEnergy(x, hz, sampleRate) {
  let re=0,im=0,norm=0
  for(let i=0;i<x.length;i++){
    const w=.5-.5*Math.cos(2*Math.PI*i/(x.length-1)),v=x[i]*w,a=2*Math.PI*hz*i/sampleRate
    re+=v*Math.cos(a);im+=v*Math.sin(a);norm+=w
  }
  return 2*Math.hypot(re,im)/norm
}

export function hasReferenceNextTone(sample) {
  return sample.newEnergy>.015 && sample.newEnergy>2*sample.oldEnergy
}
