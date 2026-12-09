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
    ![24000,48000].includes(sampleRate) && "witness_rate_unsupported",
    reference.sampleRate!==24000 && "reference_rate_unsupported",
    triggerFrames?.length!==1 ? "trigger_count_invalid" :
      !Number.isSafeInteger(triggerFrames[0]) && "trigger_frame_invalid",
    (!Number.isSafeInteger(cancelledReplyId) || cancelledReplyId<0) && "cancelled_reply_invalid",
  ].filter(Boolean)
}

export function attributeRenderedVoice(witness, reference) {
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

  const ratio=sampleRate/RATE, span=WINDOW*ratio, rendered=[]
  const start=witness.windows[0]?.startFrame
  if (!Number.isSafeInteger(start) || start<0) throw Error("missing browser samples")
  for (const chunk of witness.windows) {
    if (chunk.startFrame!==start+rendered.length) throw Error("browser render gap")
    for (const value of pcm(chunk.pcm16)) rendered.push(value)
    if (rendered.length>sampleRate*40) throw Error("browser limit exceeded")
  }
  const windows=[]
  for (let i=0;i<rendered.length;i+=span) {
    const block=rendered.slice(i,i+span)
    const power=block.reduce((sum,x)=>sum+x*x,0)
    let identity="quiet"
    if (power>block.length*AUDIBLE_RMS**2) {
      if (block.length!==span) throw Error("partial audible browser window")
      const signal=decimate(block,ratio)
      const old=bestMatch(signal,candidates[0]), next=bestMatch(signal,candidates[1])
      if (Math.max(old,next)<MIN_CORRELATION || Math.abs(old-next)<MIN_MARGIN)
        throw Error("ambiguous audible reply at render frame "+(start+i))
      identity=old>next?"old":"next"
    }
    windows.push({clockId,startFrame:start+i,endFrameExclusive:start+i+block.length,identity})
  }
  const result=measureInterruption({clockId,sampleRate,trigger:{clockId,frame:triggerFrames[0]},windows})
  return {...result, windowMs:1000*WINDOW/RATE, algorithm:"bounded-pcm-correlation-v1",
    scope:"browser-rendered attribution candidate; not calibrated for live WebRTC", windows}
}
