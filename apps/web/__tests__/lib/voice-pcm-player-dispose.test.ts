import { afterEach, describe, expect, it, vi } from "vitest"

import { PCM_FLUSH_FADE_S, createBufferSourcePcmPlayer, createWorkletPcmPlayer } from "@/lib/voice-pcm-player"

function fallbackFixture() {
  function source() {
    return { buffer: null, onended: null, start: vi.fn(), stop: vi.fn(), connect: vi.fn(), disconnect: vi.fn() }
  }
  const sources: ReturnType<typeof source>[] = []
  const gain = () => ({
    gain: { value: 1, cancelScheduledValues: vi.fn(), setValueAtTime: vi.fn(), linearRampToValueAtTime: vi.fn() },
    connect: vi.fn(), disconnect: vi.fn(),
  })
  const gains: ReturnType<typeof gain>[] = []
  const ctx = {
    currentTime: 0,
    sampleRate: 48000,
    destination: {},
    createGain() {
      const node = gain()
      gains.push(node)
      return node
    },
    createBuffer: vi.fn(() => ({ copyToChannel: vi.fn() })),
    createBufferSource() {
      const node = source()
      sources.push(node)
      return node
    },
  }
  return { ctx: ctx as unknown as AudioContext, gains, sources }
}

describe("fallback PCM terminal disposal", () => {
  afterEach(() => vi.useRealTimers())

  it("ignores late enqueue, flush and duck calls without reviving playback or progress", () => {
    vi.useFakeTimers()
    const { ctx, gains, sources } = fallbackFixture()
    const onActiveChange = vi.fn()
    const onStarted = vi.fn()
    const onAcousticTiming = vi.fn()
    const player = createBufferSourcePcmPlayer(ctx, { onActiveChange, onStarted, onAcousticTiming })
    player.enqueue(new Int16Array(4800), 48000, 1)
    ctx.currentTime = player.originTime()! + 0.01
    expect(player.playedSeconds()).toBeGreaterThan(0)
    player.dispose()

    onActiveChange.mockClear()
    onStarted.mockClear()
    onAcousticTiming.mockClear()
    player.enqueue(new Int16Array(4800), 48000, 2)
    player.flush()
    player.setDuck(true)
    player.dispose()
    expect(sources).toHaveLength(1)
    expect(gains).toHaveLength(2)
    expect(sources[0].stop).toHaveBeenCalledTimes(1)
    expect(onStarted).not.toHaveBeenCalled()
    expect(onActiveChange).not.toHaveBeenCalled()
    expect(onAcousticTiming).not.toHaveBeenCalled()
    expect(player.isActive()).toBe(false)
    expect(player.originTime()).toBeNull()
    expect(player.playedSeconds()).toBe(0)
    expect(vi.getTimerCount()).toBe(0)
  })

  it("immediately stops and detaches any barge-in fade when the session is disposed", () => {
    vi.useFakeTimers()
    const { ctx, gains, sources } = fallbackFixture()
    const player = createBufferSourcePcmPlayer(ctx)
    player.enqueue(new Int16Array(4800), 48000, 1)
    ctx.currentTime = player.originTime()! + 0.01
    player.flush()
    expect(sources[0].stop).toHaveBeenLastCalledWith(ctx.currentTime + PCM_FLUSH_FADE_S + 0.005)
    expect(gains[1].disconnect).not.toHaveBeenCalled()
    expect(vi.getTimerCount()).toBe(1)
    player.dispose()
    expect(sources[0].stop).toHaveBeenLastCalledWith()
    expect(sources[0].disconnect).toHaveBeenCalledTimes(1)
    expect(gains[1].disconnect).toHaveBeenCalledTimes(1)
    expect(vi.getTimerCount()).toBe(0)
  })
})

describe("AudioWorklet PCM terminal disposal", () => {
  afterEach(() => vi.unstubAllGlobals())

  it("clears confirmed playback and ignores a late captured worklet callback", () => {
    const { ctx } = fallbackFixture()
    const port = {
      onmessage: null as ((event: MessageEvent) => void) | null,
      postMessage: vi.fn(),
      close: vi.fn(),
    }
    vi.stubGlobal("AudioWorkletNode", class {
      port = port
      connect() {}
      disconnect() {}
    })
    const onStarted = vi.fn()
    const onActiveChange = vi.fn()
    const onAcousticTiming = vi.fn()
    const player = createWorkletPcmPlayer(ctx, { onStarted, onActiveChange, onAcousticTiming })
    const receive = port.onmessage!
    const deliver = (data: unknown) => receive({ data } as MessageEvent)
    player.enqueue(new Int16Array(4800), 48000, 1)
    deliver({ type: "started", frame: 480, epoch: 0 })
    deliver({ type: "progress", played: 960, frame: 1440, epoch: 0 })
    expect(player.originTime()).toBe(0.01)
    expect(player.playedSeconds()).toBe(0.02)

    player.dispose()
    onStarted.mockClear()
    onActiveChange.mockClear()
    onAcousticTiming.mockClear()
    deliver({ type: "started", frame: 1920, epoch: 0 })
    deliver({ type: "active", active: false, seq: 1, epoch: 0 })
    deliver({ type: "progress", played: 1440, frame: 2400, epoch: 0 })
    player.enqueue(new Int16Array(4800), 48000, 2)
    player.dispose()

    expect(onStarted).not.toHaveBeenCalled()
    expect(onActiveChange).not.toHaveBeenCalled()
    expect(onAcousticTiming).not.toHaveBeenCalled()
    expect(player.originTime()).toBeNull()
    expect(player.playedSeconds()).toBe(0)
    expect(player.isActive()).toBe(false)
    expect(port.close).toHaveBeenCalledTimes(1)
    expect(port.postMessage).toHaveBeenCalledTimes(2)
  })
})
