// Offline acceptance candidate. Correlates browser-rendered PCM with the
// reply-tagged source from the same trial. Never infer identity from timing.
import { measureInterruption } from "./matched_voice_sample_clock.mjs"

const RATE = 8000
const WINDOW = 128
const AUDIBLE_RMS = 48
const MIN_CORRELATION = .86
const MIN_MARGIN = .12

function pcm(encoded) {
  if (typeof encoded !== "string" || !/^[A-Za-z0-9+/]+={0,2}$/.test(encoded))
    throw Error("invalid PCM encoding")
  const bytes = Buffer.from(encoded, "base64")
  if (!bytes.length || bytes.length % 2 || bytes.toString("base64") !== encoded)
    throw Error("invalid PCM length or padding")
  return Array.from({ length: bytes.length / 2 }, (_, i) => bytes.readInt16LE(i * 2))
}

function decimate(data, ratio) {
  const out = []
  for (let i = 0; i + ratio <= data.length; i += ratio) {
    let sum = 0
    for (let j = 0; j < ratio; j++) sum += data[i+j]
    out.push(sum / ratio)
  }
  return out
}

function correlationWindow(data) {
  if (data.length % WINDOW === 0) return decimate(data, data.length / WINDOW)
  // Browser render frames remain on their native clock. Average fractional
  // sample coverage only in the correlation copy of this rounded window.
  return Array.from({ length: WINDOW }, (_, i) => {
    const left = i * data.length / WINDOW
    const right = (i + 1) * data.length / WINDOW
    let sum = 0
    for (let j = Math.floor(left); j < Math.ceil(right); j++) {
      sum += data[j] * (Math.min(j + 1, right) - Math.max(j, left))
    }
    return sum / (right - left)
  })
}

function bestMatch(signal, candidates) {
  const mean = signal.reduce((a,b) => a+b, 0) / signal.length
  const centered = signal.map(x => x-mean)
  const norm = centered.reduce((a,b) => a+b*b, 0)
  if (!norm) return -1
  let best = -1
  for (const data of candidates) {
    const sums = new Float64Array(data.length+1), squares = new Float64Array(data.length+1)
    for (let i=0;i<data.length;i++) {
      sums[i+1]=sums[i]+data[i]
      squares[i+1]=squares[i]+data[i]*data[i]
    }
    for (let i=0;i+signal.length<=data.length;i++) {
      const end=i+signal.length, sum=sums[end]-sums[i]
      const energy=squares[end]-squares[i]-sum*sum/signal.length
      if (energy<signal.length*AUDIBLE_RMS**2) continue
      let dot=0
      for (let j=0;j<centered.length;j++) dot+=centered[j]*data[i+j]
      best=Math.max(best,Math.abs(dot)/Math.sqrt(norm*energy))
    }
  }
  return best
}

function identify(signal, candidates, remainingSplits) {
  if (signal.reduce((sum,x)=>sum+x*x,0)<=signal.length*AUDIBLE_RMS**2) return "quiet"
  const old=bestMatch(signal,candidates[0]), next=bestMatch(signal,candidates[1])
  if (Math.max(old,next)>=MIN_CORRELATION && Math.abs(old-next)>=MIN_MARGIN)
    return old>next?"old":"next"
  if (!remainingSplits) return null
  const middle=signal.length/2
  const a=identify(signal.slice(0,middle),candidates,remainingSplits-1)
  const b=identify(signal.slice(middle),candidates,remainingSplits-1)
  // An audible child must have a unique match, and two different replies
  // cannot be folded into one measurement interval.
  if (!a || !b || (a!=="quiet" && b!=="quiet" && a!==b)) return null
  return a==="quiet"?b:a
}

// For an ambiguous synthetic edge, compare waveform shape independently of
// gain in each 1 ms bin. Quiet bins cannot vote for a reply and are kept in
// the raw continuity check. This fallback does not apply to provider speech.
function matchFixtureEnvelope(signal, candidates, tailStart = signal.length) {
  const active=[]
  for(let i=0;i<signal.length;i+=8) {
    let power=0
    for(let j=i;j<i+8;j++)power+=signal[j]**2
    if(power>8*AUDIBLE_RMS**2)active.push({i,norm:Math.sqrt(power)})
  }
  if(active.length<4)return null
  const best=candidates.map(runs=>{
    let score=-1
    for (const source of runs) {
      for(let offset=0;offset+signal.length<=source.length;offset++){
        let correlation=0, tail=0, tailCount=0
        for(const {i,norm} of active){
          let dot=0, power=0
          for(let j=i;j<i+8;j++){const v=source[offset+j];dot+=v*signal[j];power+=v*v}
          const bin=power>0?dot/(norm*Math.sqrt(power)):0
          correlation+=bin
          if(i>=tailStart){tail+=bin;tailCount++}
        }
        // When borrowing preceding phase context, the tail must match at the
        // same source offset and polarity on its own. Strong preceding audio
        // cannot outvote a discordant or mixed tail.
        if(tailCount && Math.sign(tail)*Math.sign(correlation)<1)continue
        if(tailCount && Math.abs(tail/tailCount)<MIN_CORRELATION)continue
        score=Math.max(score,Math.abs(correlation/active.length))
      }
    }
    return score
  })
  return Math.max(...best)>=MIN_CORRELATION && Math.abs(best[0]-best[1])>=MIN_MARGIN
    ? (best[0]>best[1]?"old":"next") : null
}

// Inspect the original render samples, not the gain-normalized matcher.
// Do not bridge a sustained quiet span between two proven pieces of the
// same continuous tone. The intentional silence between replies is outside
// each reply's own bounds. Unknown audio is still rejected separately.
function assertFixtureContinuity(rendered, windows, start, sampleRate) {
  for(const identity of ["old","next"]) {
    const proven=windows.filter(w=>w.identity===identity)
    if(proven.length<2)continue
    const first=proven[0].endFrameExclusive-start
    const limit=proven.at(-1).startFrame-start
    let quiet=0
    for(let ms=0;;ms++) {
      const left=first+Math.round(ms*sampleRate/1000)
      const right=first+Math.round((ms+1)*sampleRate/1000)
      if(right>limit)break
      let power=0
      for(let i=left;i<right;i++)power+=rendered[i]**2
      quiet=power<=(right-left)*AUDIBLE_RMS**2?quiet+1:0
      if(quiet>=4)throw Error("audible continuity gap within "+identity+" reply at render frame "+
        (start+first+Math.round((ms-quiet+1)*sampleRate/1000)))
    }
  }
}

// Fixed labels only: never include capture IDs, source audio, or reply IDs in evidence artifacts.
export function attributionEvidenceIssues(witness, reference) {
  if (!witness) return ["witness_missing"]
  if (!reference) return ["reference_missing"]
  const {clockId,sampleRate,triggerFrames,cancelledReplyId} = witness
  return [
    !/^[a-f0-9]{32}$/.test(witness.captureId ?? "") && "capture_id_invalid",
    reference.captureId!==witness.captureId && "capture_id_mismatch",
    !["pcm","native"].includes(witness.path) && "playback_path_invalid",
    reference.path!==witness.path && "playback_path_mismatch",
    !reference.complete && "reference_incomplete",
    witness.truncated && "witness_truncated",
    !clockId && "clock_missing",
    ![24000,44100,48000].includes(sampleRate) && "witness_rate_unsupported",
    reference.sampleRate!==24000 && "reference_rate_unsupported",
    triggerFrames?.length!==1 ? "trigger_count_invalid" :
      !Number.isSafeInteger(triggerFrames[0]) && "trigger_frame_invalid",
    (!Number.isSafeInteger(cancelledReplyId) || cancelledReplyId<0) && "cancelled_reply_invalid",
  ].filter(Boolean)
}

export function attributeRenderedVoice(witness, reference, {fixtureEdgeSplits=false}={}) {
  const issues=attributionEvidenceIssues(witness,reference)
  if (issues.length) throw Error("unpaired or incomplete attribution evidence: "+issues.join(","))
  const {clockId,sampleRate,triggerFrames,cancelledReplyId} = witness
  if (reference.chunks?.length>5000 || witness.windows?.length>12000)
    throw Error("capture limit exceeded")

  let offset=0, run=null
  const runs=[]
  for (const chunk of reference.chunks) {
    if (chunk.sourceStartFrame!==offset || !Number.isSafeInteger(chunk.replyId) || chunk.replyId<0)
      throw Error("invalid source sequence")
    const data=pcm(chunk.pcm16)
    offset+=data.length
    if (offset>24000*40) throw Error("source limit exceeded")
    if (!run || chunk.replyId!==run.id) runs.push(run={id:chunk.replyId,data:[]})
    for (const value of data) run.data.push(value)
  }
  const ids=[...new Set(runs.map(r=>r.id))]
  if (offset!==reference.frames || ids.length!==2 || ids[0]!==cancelledReplyId || ids[1]<=ids[0])
    throw Error("expected two source replies with known cancellation")
  const candidates=ids.map(id=>runs.filter(r=>r.id===id).map(r=>decimate(r.data,3)))

  const framesPerWindow=WINDOW*sampleRate/RATE, rendered=[]
  const start=witness.windows[0]?.startFrame
  if (!Number.isSafeInteger(start) || start<0) throw Error("missing browser samples")
  const hasObservedClock=witness.windows.some(chunk=>chunk.observedFrame!==undefined)
  let clockAllowanceFrames=0
  for (const [i,chunk] of witness.windows.entries()) {
    if (hasObservedClock) {
      const deviation=chunk.startFrame-chunk.observedFrame
      // Chromium can repeat one frame stamp while producing distinct quanta.
      // Require the independent sample count, preserve raw stamps, and fail
      // unexplained drift rather than inventing or dropping audible blocks.
      if (!Number.isSafeInteger(chunk.observedFrame) || Math.abs(deviation)>128 ||
          (deviation!==0 && (i===0 || witness.windows[i-1].observedFrame!==witness.windows[i-1].startFrame ||
            !witness.windows[i+1] || witness.windows[i+1].observedFrame!==witness.windows[i+1].startFrame)))
        throw Error("unreconciled browser clock stamp")
      if (deviation!==0) clockAllowanceFrames=128
    }
    if (chunk.startFrame!==start+rendered.length) throw Error("browser render gap")
    for (const value of pcm(chunk.pcm16)) rendered.push(value)
    if (rendered.length>sampleRate*40) throw Error("browser limit exceeded")
  }
  const windows=[]
  for (let index=0;Math.round(index*framesPerWindow)<rendered.length;index++) {
    const i=Math.round(index*framesPerWindow), end=Math.round((index+1)*framesPerWindow)
    const block=rendered.slice(i,end)
    const power=block.reduce((sum,x)=>sum+x*x,0)
    let identity="quiet"
    if (power>block.length*AUDIBLE_RMS**2) {
      if (block.length!==end-i) {
        windows.push({clockId,startFrame:start+i,endFrameExclusive:start+i+block.length,identity:"partial"})
        continue
      }
      const signal=correlationWindow(block)
      // A synthetic tone crossing an arbitrary block edge can be partly
      // silent or faded. Keep the same thresholds on the audible slices (at
      // least 4 ms), and the original 16 ms timing bound. Paid speech keeps
      // the existing full-window matcher until separate calibration.
      identity=identify(signal,candidates,fixtureEdgeSplits?2:0)
      if (!identity && fixtureEdgeSplits) identity=matchFixtureEnvelope(signal,candidates)
      if (!identity && fixtureEdgeSplits && (windows.at(-1)?.identity==="old" || windows.at(-1)?.identity==="next")) {
        const bins=Array.from({length:16},(_,i)=>signal.slice(i*8,i*8+8)
          .reduce((sum,x)=>sum+x*x,0)>8*AUDIBLE_RMS**2)
        const active=bins.lastIndexOf(true)+1
        // Only short ending fragments, never an onset, an interior gap, or
        // separated islands. Keep the 16 ms timing bound as before.
        if(active>0 && active<4 && bins.slice(0,active).every(Boolean)) {
          const contextFrames=Math.round(sampleRate*.008)
          const shifted=correlationWindow(rendered.slice(i-contextFrames,end-contextFrames))
          const tail=matchFixtureEnvelope(shifted,candidates,64)
          if(tail===windows.at(-1).identity)identity=tail
        }
      }
      if (!identity || identity==="quiet") identity="unknown"
    }
    windows.push({clockId,startFrame:start+i,endFrameExclusive:start+i+block.length,identity})
  }
  if(fixtureEdgeSplits)assertFixtureContinuity(rendered,windows,start,sampleRate)
  if(windows.some(w=>w.identity==="partial"))throw Error("partial audible browser window")
  const unknown=windows.find(w=>w.identity==="unknown")
  if(unknown)throw Error("ambiguous audible reply at render frame "+unknown.startFrame)
  const result=measureInterruption({clockId,sampleRate,trigger:{clockId,frame:triggerFrames[0]},windows})
  // Never let clock reconciliation move a trial under the acceptance limit.
  const clockAllowanceMs=1000*clockAllowanceFrames/sampleRate
  return {...result, interruptResidualMs:result.interruptResidualMs+clockAllowanceMs, clockAllowanceMs, windowMs:1000*WINDOW/RATE, algorithm:"bounded-pcm-correlation-v1",
    scope:"browser-rendered attribution candidate; not calibrated for live WebRTC", windows}
}
