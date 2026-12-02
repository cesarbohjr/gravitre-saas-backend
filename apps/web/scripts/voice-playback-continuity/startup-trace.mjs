// Worklet and posting timestamps share the AudioContext frame clock. Dispatch
// deltas are quantum-resolution observations, not wall-clock/network latency.
export function summarizeStartupTrace({ startupTrace, sampleRate, firstPushFrame, secondPushFrame, flushFrame }) {
  if (!Array.isArray(startupTrace) || startupTrace.length !== 2 || !(sampleRate > 0)) {
    throw new Error("Missing two-epoch startup trace")
  }
  const ms = frames => frames * 1000 / sampleRate
  return startupTrace.map((trace, epoch) => {
    const { decision, admissions } = trace
    const { frame, reason, buffered, lead, waited } = decision ?? {}
    const push = epoch === 0 ? firstPushFrame : secondPushFrame
    const prime = frame - waited
    if (trace.epoch !== epoch || trace.truncated !== false || !Number.isInteger(frame) ||
        !Number.isInteger(waited) || waited < 0 || !Number.isInteger(buffered) || buffered <= 0 ||
        !Number.isInteger(lead) || lead <= 0 || !["reserve_ready", "timeout"].includes(reason) ||
        (reason === "reserve_ready" && buffered < lead) || frame < push ||
        (epoch === 0 && frame >= flushFrame) || !Array.isArray(admissions) || !admissions.length || admissions.length > 64) {
      throw new Error("Invalid or incomplete worklet startup decision")
    }
    let previousSeq = 0
    let previousFrame = -1
    let totalFrames = 0
    const dispatch = admissions.map(({ seq, postedFrame, admittedFrame, frames }) => {
      if (!Number.isInteger(seq) || seq <= previousSeq || !Number.isInteger(postedFrame) || postedFrame < push ||
          !Number.isInteger(admittedFrame) || admittedFrame < previousFrame || admittedFrame > frame ||
          !Number.isInteger(frames) || frames <= 0) throw new Error("Invalid packet admission")
      previousSeq = seq
      previousFrame = admittedFrame
      totalFrames += frames
      return admittedFrame - postedFrame
    }).sort((a, b) => a - b)
    if (admissions[0].admittedFrame !== prime || totalFrames !== buffered) throw new Error("Startup admission does not reconcile to queue state")
    return {
      epoch, reason, admissionCount: admissions.length,
      firstArrivalToPostMs: ms(admissions[0].postedFrame - push),
      firstPostToAdmissionMs: ms(admissions[0].admittedFrame - admissions[0].postedFrame),
      postToAdmissionP95Ms: ms(dispatch[Math.ceil(dispatch.length * 0.95) - 1]),
      admissionToDecisionMs: ms(waited),
      reserveMs: ms(buffered), targetMs: ms(lead),
    }
  })
}
