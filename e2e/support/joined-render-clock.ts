// Metadata for the provider-free joined browser witness only. A sequence
// diagnoses a missing message; it is never an alternate audio clock.
export type JoinedClockWindow = {
  startFrame: number
  renderTime: number
  sequence: number
  inputFrames: number
}

export function joinedClockFault(
  last: JoinedClockWindow | undefined, current: JoinedClockWindow, frames: number, sampleRate: number,
) {
  const brief = (w: JoinedClockWindow) => ({
    startFrame: w.startFrame, sequence: w.sequence, renderTime: w.renderTime, inputFrames: w.inputFrames,
  })
  const fault = (kind: string) => ({
    kind, frames, sampleRate, last: last ? brief(last) : null, current: brief(current),
  })
  if (!Number.isSafeInteger(current.startFrame) || current.startFrame < 0
      || !Number.isSafeInteger(current.sequence) || current.sequence < 0
      || !Number.isSafeInteger(current.inputFrames) || ![0, frames].includes(current.inputFrames)
      || !Number.isFinite(current.renderTime) || current.renderTime < 0) return fault("invalid_metadata")
  if (Math.abs(current.renderTime * sampleRate - current.startFrame) > 0.5) return fault("clock_disagreement")
  if (current.sequence !== (last ? last.sequence + 1 : 0)) return fault("worklet_sequence_discontinuity")
  if (!last) return null
  const advance = current.startFrame - last.startFrame
  if (advance === frames) return null
  return fault(advance === 0 ? "repeated_render_frame" : advance < 0 ? "render_clock_reversed" : "render_frame_discontinuity")
}
