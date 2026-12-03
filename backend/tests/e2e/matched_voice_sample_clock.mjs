// Test-only evidence reducer. Positions are absolute sample frames from a
// single browser AudioContext, never server timestamps or arrival times.
export function measureInterruption({clockId,sampleRate,trigger,windows}) {
  const validFrame = n => Number.isSafeInteger(n) && n >= 0
  if (!clockId || !Number.isFinite(sampleRate) || sampleRate <= 0 ||
      trigger?.clockId !== clockId || !validFrame(trigger.frame) ||
      !Array.isArray(windows) || windows.length === 0) throw Error("missing render clock evidence")
  let end = null, lastOldEnd = null, oldBeforeCut = false, firstNewStart = null
  let oldAfterNew = false
  for (const w of windows) {
    if (w.clockId !== clockId || !validFrame(w.startFrame) || !validFrame(w.endFrameExclusive) ||
        w.endFrameExclusive <= w.startFrame || (end !== null && end !== w.startFrame) ||
        !["old", "next", "quiet"].includes(w.identity)) throw Error("invalid or discontinuous render witness")
    end = w.endFrameExclusive
    if (w.identity === "old") {
      oldBeforeCut ||= w.endFrameExclusive <= trigger.frame
      lastOldEnd = end
      oldAfterNew ||= firstNewStart !== null
    }
    if (w.identity === "next") {
      if (w.startFrame < trigger.frame) throw Error("next reply before trigger")
      firstNewStart ??= w.startFrame
    }
  }
  if (!oldBeforeCut || firstNewStart === null || end < Math.max(firstNewStart, trigger.frame) + sampleRate * .3)
    throw Error("missing old onset, next onset, or post-trigger observation")
  return {clockId,sampleRate,triggerFrame:trigger.frame,lastOldEndFrameExclusive:lastOldEnd,
    firstNewFrame:firstNewStart,oldAfterNew,oldReplyAudiblyStarted:true,
    interruptResidualMs:1000*Math.max(0,lastOldEnd-trigger.frame)/sampleRate}
}
