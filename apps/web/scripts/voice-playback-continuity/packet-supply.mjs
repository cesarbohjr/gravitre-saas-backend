const PCM_SAMPLE_RATE = 24000

export function measureSupplyWindow(packets, startFrame, endFrame, outputSampleRate) {
  if (!packets.length || packets.some((packet, index) =>
    !Number.isSafeInteger(packet.frame) || packet.frame < 0 ||
    !Number.isSafeInteger(packet.byteLength) || packet.byteLength <= 0 ||
    (index > 0 && packet.frame < packets[index - 1].frame))) {
    throw new Error("Invalid packet arrival evidence")
  }

  const firstPacketFrame = packets[0].frame
  const toMs = frames => frames * 1000 / outputSampleRate
  const bounds = [1, .99, .97, .95].map(rate => {
    let bytes = 0
    let earliestStartFrame = firstPacketFrame
    for (const packet of packets) {
      if (packet.frame > endFrame) break
      const supplied = Math.floor(bytes / 2) * outputSampleRate / PCM_SAMPLE_RATE
      // Continuous playback at this rate may only consume PCM that arrived
      // before the packet in question. Worklet delivery and FIR delay are
      // outside this optimistic supply-only bound.
      earliestStartFrame = Math.max(earliestStartFrame, packet.frame - supplied / rate)
      bytes += packet.byteLength
    }
    return {
      rate,
      earliestStartFrame,
      maxSupplyDeficitMs: startFrame < 0 ? 0 : toMs(Math.max(0, earliestStartFrame - startFrame) * rate),
    }
  })

  return {
    firstPacketFrame,
    audibleStartFrame: startFrame,
    packetCount: packets.length,
    observedStartupMs: startFrame < 0 ? null : toMs(startFrame - firstPacketFrame),
    supplyRequiredWaitMs: toMs(bounds[0].earliestStartFrame - firstPacketFrame),
    startupAboveSupplyBoundMs: startFrame < 0 ? null : toMs(Math.max(0, startFrame - bounds[0].earliestStartFrame)),
    bounds,
  }
}
