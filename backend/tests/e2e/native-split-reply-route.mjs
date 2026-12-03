// Test-only receiver selection on the negotiated MID and ordered control channel.
// No tone classification, guessed frame identity, or implicit fallback.
export function bindReplacementRoute({mid, oldGain, nextGain, context}) {
  if (typeof mid !== 'string' || !mid || oldGain === nextGain) throw Error('invalid route binding')
  let switched = false
  return message => {
    if (switched || message?.type !== 'qa-reply-switch' || message.generation !== 2 || message.mid !== mid) return null
    const at = context.currentTime
    oldGain.setValueAtTime(0, at)
    nextGain.setValueAtTime(1, at)
    switched = true
    return at
  }
}

export function applyNativeReceiverTarget(receiver, targetMs) {
  if (!receiver) throw Error('native audio receiver missing')
  if (targetMs == null) return receiver.jitterBufferTarget ?? null
  if (!('jitterBufferTarget' in receiver)) throw Error('native jitterBufferTarget unsupported')
  receiver.jitterBufferTarget = targetMs
  if (receiver.jitterBufferTarget !== targetMs) throw Error('native jitterBufferTarget not applied')
  return receiver.jitterBufferTarget
}
