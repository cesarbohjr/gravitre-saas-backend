// Deterministic known mono probes; does not use or change any promotion gate.
import { writeFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { REFERENCE_CALLBACK_FRAMES as BLOCK, referenceToneEnergy } from './reference-tone-observation.mjs'
import { decomposeCallbackGap } from './analyze-native-receiver-continuity.mjs'

const RATE=48000
export function sampleMonoGap(gapFrames, offsetFrames) {
  if(!Number.isSafeInteger(gapFrames)||gapFrames<0||gapFrames>BLOCK||
     !Number.isSafeInteger(offsetFrames)||offsetFrames<0||offsetFrames>=BLOCK) throw Error('Invalid known mono gap')
  const start=3*BLOCK+offsetFrames
  const pcm=Float32Array.from({length:7*BLOCK},(_,i)=>i>=start&&i<start+gapFrames?0:.17*Math.sin(2*Math.PI*1700*i/RATE))
  const samples=Array.from({length:7},(_,i)=>{
    const b=pcm.subarray(i*BLOCK,(i+1)*BLOCK)
    const rms=Math.sqrt(b.reduce((sum,v)=>sum+v*v,0)/b.length)
    return {t:1000*i*BLOCK/RATE,rms,oldEnergy:referenceToneEnergy(b,1100,RATE),newEnergy:referenceToneEnergy(b,1700,RATE)}
  })
  const d=decomposeCallbackGap(samples,0)
  return {gapFrames,offsetFrames,observedGapFrames:Math.round(d.gap),skippedRms:d.skipped.map(s=>s.rms),
    skippedNextEnergy:d.skipped.map(s=>s.newEnergy)}
}

export function runCalibration() {
  return [0,240,480,720,960].map(gapFrames=>{
    const gapCounts={}
    for(let offset=0;offset<BLOCK;offset+=16){
      const key=sampleMonoGap(gapFrames,offset).observedGapFrames
      gapCounts[key]=(gapCounts[key]??0)+1
    }
    return {gapFrames,offsetCount:BLOCK/16,gapCounts}
  })
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  if(!process.argv[2])throw Error('Usage: calibration CALIBRATION.json')
  const result={sourceSha:process.env.GITHUB_SHA??null,syntheticOnly:true,sampleRate:RATE,callbackFrames:BLOCK,
    controlledCenteredGap:sampleMonoGap(720,(BLOCK-720)/2),sweep:runCalibration()}
  writeFileSync(process.argv[2],JSON.stringify(result,null,2)+'\n')
}
