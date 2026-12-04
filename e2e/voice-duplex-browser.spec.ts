import { test, expect } from "@playwright/test"

test.describe("Voice duplex browser pipeline", () => {
  test("mic open streams PCM and completes a session turn", async ({ page, context }) => {
    await context.grantPermissions(["microphone"])
    await page.route("**/api/voice/stt/live-token", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ws_url: "wss://api.deepgram.com/v1/listen?model=nova-2", access_token: "harness-token", authorization: "Bearer harness-token", expires_in_seconds: 60, encoding: "linear16", sample_rate: 16000, provider: "deepgram" }) })
    })
    await page.route("**/api/voice/turn-taking/event", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ state: {}, finalized_transcript: "hello harness" }) })
    })
    await page.route("**/api/voice/session/turn", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/x-ndjson", body: JSON.stringify({ type: "voice.turn.complete", text: "Harness heard you.", transcript: "Harness heard you." }) + "\\n" })
    })
    await page.goto("/e2e/voice-duplex?transport=http")

    const harness = page.getByTestId("voice-duplex-harness")
    await expect(harness).toBeVisible()
    // The mocks are installed in a client effect. Waiting for the explicit
    // readiness bit prevents Playwright from clicking during hydration before
    // WebSocket/fetch/AudioContext have been replaced.
    await expect.poll(async () => harness.getAttribute("data-ready"), { timeout: 10_000 }).toBe("true")

    await page.getByTestId("voice-duplex-start").click()

    await expect.poll(async () => harness.getAttribute("data-ws-open"), { timeout: 15_000 }).toBe("true").catch(async (err) => {
      const state = {
        wsOpen: await harness.getAttribute("data-ws-open"),
        presence: await harness.getAttribute("data-presence"),
        active: await harness.getAttribute("data-active"),
        error: await harness.getAttribute("data-last-error"),
        audioContext: await harness.getAttribute("data-capture-ctx-state"),
      }
      throw new Error(`Voice duplex socket did not open. Harness state: ${JSON.stringify(state)}\n${err instanceof Error ? err.message : String(err)}`)
    })

    // The harness constructs the capture context autoplay-blocked, so this only
    // reaches "running" if the hook explicitly resumes it.
    await expect
      .poll(async () => harness.getAttribute("data-capture-ctx-state"), { timeout: 15_000 })
      .toBe("running")

    await expect
      .poll(async () => Number(await harness.getAttribute("data-pcm-bytes")), { timeout: 15_000 })
      .toBeGreaterThan(0)

    await expect
      .poll(async () => harness.getAttribute("data-session-turn"), { timeout: 20_000 })
      .toBe("true")
  })

  /**
   * Production transport. The browser runs the real hook's Pipecat branch over a
   * real WebSocket to backend/tests/e2e/pipecat_voice_harness_server.py, which
   * runs the production pipeline builder (serializer, transport, Flux turn
   * strategies, speculative processor, Cognitive LLM bridge, interrupt reporter,
   * durable history load and persistence). Deepgram, ElevenLabs, the reasoning
   * model and Supabase are replaced there; auth and the production router are
   * not covered.
   */
  test.describe("pipecat transport", () => {
    // The app CSP allows only wss: sockets; the local harness server is plain ws://.
    test.use({ bypassCSP: true })

    test("mic PCM reaches the server pipeline and the spoken reply plays back", async ({ page, context, request }) => {
      const wsBase = process.env.PIPECAT_HARNESS_URL ?? "http://127.0.0.1:8799"
      await context.grantPermissions(["microphone"])
      const before = await (await request.get(`${wsBase}/harness/state`)).json()

      await page.goto(`/e2e/voice-duplex?transport=pipecat&ws=${encodeURIComponent(wsBase)}`)
      const harness = page.getByTestId("voice-duplex-harness")
      await expect(harness).toHaveAttribute("data-transport", "pipecat")
      await expect.poll(async () => harness.getAttribute("data-ready"), { timeout: 10_000 }).toBe("true")

      await page.getByTestId("voice-duplex-start").click()

      const snapshot = async () => ({
        wsOpen: await harness.getAttribute("data-ws-open"),
        sessionReady: await harness.getAttribute("data-session-ready"),
        presence: await harness.getAttribute("data-presence"),
        error: await harness.getAttribute("data-last-error"),
        pcmBytes: await harness.getAttribute("data-pcm-bytes"),
        audioFrames: await harness.getAttribute("data-audio-frames"),
        captureCtx: await harness.getAttribute("data-capture-ctx-state"),
      })
      const explain = (what: string) => async (err: unknown) => {
        const server = await (await request.get(`${wsBase}/harness/state`)).json()
        throw new Error(`${what}. Harness state: ${JSON.stringify(await snapshot())}\nDispatch: ${JSON.stringify(server.dispatch_events ?? [])}\n${err instanceof Error ? err.message : String(err)}`)
      }

      await expect
        .poll(async () => harness.getAttribute("data-session-ready"), { timeout: 20_000 })
        .toBe("true")
        .catch(explain("Pipecat session never became ready"))

      // Explicit local capture runs on the actual post-duck Pipecat output.
      // This is a synthetic-provider browser integration check, NOT physical listening.
      const startCapture = page.getByTestId("acoustic-capture-start")
      await expect(startCapture).toBeEnabled()
      await startCapture.click()
      await expect(page.getByTestId("acoustic-capture-stop")).toBeEnabled()

      // The capture context only runs if the hook resumes it; no PCM flows otherwise.
      await expect
        .poll(async () => harness.getAttribute("data-capture-ctx-state"), { timeout: 15_000 })
        .toBe("running")
      await expect
        .poll(async () => Number(await harness.getAttribute("data-pcm-bytes")), { timeout: 15_000 })
        .toBeGreaterThan(0)

      // The server starts the user turn only after it has received real PCM, so a
      // completed turn proves browser capture reached the Pipecat pipeline.
      await expect
        .poll(async () => harness.getAttribute("data-assistant-text"), { timeout: 30_000 })
        .toBe("Acme is the priority account this quarter. Northwind comes next.")
        .catch(explain("Pipecat turn did not complete"))
      await expect(harness).toHaveAttribute("data-user-text", "which account is our priority this quarter")

      // Synthesized audio came back over the socket for playback.
      await expect
        .poll(async () => Number(await harness.getAttribute("data-audio-frames")), { timeout: 15_000 })
        .toBeGreaterThan(0)

      // Stopping creates local Blob URLs. These are never uploaded by the test.
      await page.getByTestId("acoustic-capture-stop").click()
      const audioDownload = page.getByRole("link", { name: "Save audio recording" })
      const timingDownload = page.getByRole("link", { name: "Save timing manifest" })
      await expect(audioDownload).toBeVisible()
      await expect(timingDownload).toBeVisible()
      const downloadPromise = page.waitForEvent("download")
      await timingDownload.click()
      const download = await downloadPromise
      expect(download.suggestedFilename()).toBe("gravitre-acoustic-timeline.json")

      // Server side: the turn ran on the durable seed and was persisted to the
      // same conversation the browser adopted.
      const after = await (await request.get(`${wsBase}/harness/state`)).json()
      const conversationId = after.seeded_conversation_id as string
      await expect(harness).toHaveAttribute("data-conversation-id", conversationId)
      expect(after.pcm_bytes_in).toBeGreaterThan(0)
      expect(after.live_acoustic_analysis_calls).toBe(0)
      expect(after.live_acoustic_observation).toMatchObject({ enabled: false, max_seconds: 0, learning_eligible: false, reason: "retired_from_live_pipeline" })
      expect(after.llm_queries.length).toBeGreaterThan(before.llm_queries.length)
      const stages = (after.dispatch_events as Array<{stage: string; provisional?: boolean}> )
      expect(stages.filter(e => e.stage === "context_received" && !e.provisional)).toHaveLength(1)
      expect(stages.filter(e => e.stage === "context_accepted")).toHaveLength(1)
      expect(stages.filter(e => e.stage === "final_forwarded")).toHaveLength(1)
      expect(stages.filter(e => e.stage === "stop_forwarded")).toHaveLength(1)
      expect(after.prompt_calls).toBeGreaterThan(before.prompt_calls ?? 0)
      expect(after.guard_passes).toBeGreaterThan(before.guard_passes ?? 0)
      expect(after.durable_history_seen.at(-1)).toEqual([
        "Remember that Acme is the priority account.",
        "Noted, Acme is the priority.",
      ])
      const state = after.conversation_task_states.find((row: {id: string}) => row.id === conversationId)?.task_state
      expect(state?.recent_user_messages).toContain("which account is our priority this quarter")
      expect(state?.task_revision).toBeGreaterThan(0)
      const persisted = (after.conversation_messages as Array<{ conversation_id: string; role: string; content: string }>)
        .filter((row) => row.conversation_id === conversationId)
        .map((row) => [row.role, row.content])
      expect(persisted).toEqual(
        expect.arrayContaining([
          ["user", "which account is our priority this quarter"],
          ["assistant", "Acme is the priority account this quarter. Northwind comes next."],
        ]),
      )
    })
  })
})


test.describe("isolated live candidate browser journey", () => {
  test.use({ bypassCSP: true })
  test("live provider: browser PCM interruption and recovery", async ({ page,context,request }) => {
    test.skip(process.env.VOICE_BROWSER_LIVE_PROVIDER !== "1", "Explicit isolated provider run only")
    const base = process.env.PIPECAT_HARNESS_URL ?? "http://127.0.0.1:8799"
    const health = await (await request.get(base+"/health")).json()
    expect(health.mode).toBe("live")
    await context.grantPermissions(["microphone"])
    await page.goto("/e2e/voice-duplex?transport=pipecat&ws="+encodeURIComponent(base))
    const h = page.getByTestId("voice-duplex-harness")
    await expect(h).toHaveAttribute("data-ready","true")
    await page.getByTestId("voice-duplex-start").click()
    await expect(h).toHaveAttribute("data-session-ready","true")
    await page.getByTestId("acoustic-capture-start").click()
    await expect.poll(async()=>Number(await h.getAttribute("data-pcm-bytes"))).toBeGreaterThan(0)
    await expect.poll(async()=>Number(await h.getAttribute("data-latest-audio-reply")),{timeout:40000}).toBeGreaterThan(0)
    const old = Number(await h.getAttribute("data-latest-audio-reply"))
    await page.getByTestId("voice-duplex-interrupt").click()
    await expect.poll(async()=>Number(await h.getAttribute("data-interrupted-reply"))).toBeGreaterThanOrEqual(old)
    await page.evaluate(()=>window.__voiceDuplexHarness?.submitFinal("please give me the recovery status"))
    await expect.poll(async()=>Number(await h.getAttribute("data-latest-audio-reply")),{timeout:40000}).toBeGreaterThan(old)
    await expect(h).toHaveAttribute("data-assistant-text","The recovery response is ready. Thank you for waiting.",{timeout:40000})
    await expect(h).toHaveAttribute("data-ws-open","true")
    await expect(h).toHaveAttribute("data-stale-audio-frames","0")
    // Allow the short recovery reply to drain before stopping the local capture.
    await expect(h).toHaveAttribute("data-presence","listening",{timeout:40000})
    await page.getByTestId("acoustic-capture-stop").click()
    const manifestLink = page.getByRole("link",{name:"Save timing manifest"})
    await expect(manifestLink).toBeVisible()
    const manifest = await manifestLink.evaluate(async el=>await (await fetch((el as HTMLAnchorElement).href)).json())
    expect(manifest.limits.observations_truncated).toBe(false)
    const observations = manifest.observations as Array<{event:string;monotonic_ms:number;reply_id?:number}>
    const interrupt = observations.find(e=>e.event==="server_interrupted" && e.reply_id===old)
    expect(interrupt).toBeDefined()
    expect(observations.some(e=>e.event==="playback_started" && e.monotonic_ms<interrupt!.monotonic_ms)).toBe(true)
    expect(observations.some(e=>e.event==="playback_started" && e.monotonic_ms>interrupt!.monotonic_ms)).toBe(true)
    const state = await (await request.get(base+"/harness/state")).json()
    expect(state.provider_mode).toBe("live")
    expect(state.candidate_id).toBe(process.env.VOICE_BROWSER_CANDIDATE_ID)
    expect(state.candidate_model).toBe(process.env.VOICE_BROWSER_MODEL)
    expect(state.llm_queries).toContain("please give me the recovery status")
    await test.info().attach("live-browser-timing",{body:JSON.stringify({source_sha:process.env.GITHUB_SHA,candidate_id:state.candidate_id,model:state.candidate_model,manifest}),contentType:"application/json"})
  })
})


// Isolate receiver protocol and real WebAudio from synthetic upstream TTS.
// Playwright intercepts the WebSocket; no provider or production endpoint is used.
test.describe("strict generation browser acceptance", () => {
  test.use({ bypassCSP: true })
  for (const fallback of [false, true]) {
    test(`strict generation recovery and reconnect (${fallback ? "buffer-source" : "worklet"})`, async ({ page, context }) => {
      await context.grantPermissions(["microphone"])
      await page.addInitScript(({ fallback }) => {
        const w = window as any
        w.__generationPlayback = { worklet: [], buffers: [], stops: 0 }
        const replySources = new WeakSet<AudioBufferSourceNode>()
        const stop = AudioBufferSourceNode.prototype.stop
        AudioBufferSourceNode.prototype.stop = function (...args: Parameters<typeof stop>) {
          if (replySources.has(this)) w.__generationPlayback.stops++
          return stop.apply(this, args)
        }
        const Native = window.AudioWorkletNode
        if (fallback) {
          w.AudioWorkletNode = class extends Native {
            constructor(ctx: BaseAudioContext, name: string, options?: AudioWorkletNodeOptions) {
              if (name === "gravitre-pcm-player") throw new Error("forced acceptance fallback")
              super(ctx, name, options)
            }
          }
        } else {
          w.AudioWorkletNode = class extends Native {
            constructor(ctx: BaseAudioContext, name: string, options?: AudioWorkletNodeOptions) {
              super(ctx, name, options)
              if (name === "gravitre-pcm-player") {
                const original = this.port.postMessage.bind(this.port)
                this.port.postMessage = ((msg: any, ...args: any[]) => {
                  w.__generationPlayback.worklet.push({ type: msg.type, replyId: msg.replyId, epoch: msg.epoch })
                  return (original as any)(msg, ...args)
                }) as typeof this.port.postMessage
              }
            }
          }
        }
        const start = AudioBufferSourceNode.prototype.start
        AudioBufferSourceNode.prototype.start = function (...args: Parameters<typeof start>) {
          if (this.buffer) {
            const samples = this.buffer.getChannelData(0)
            // unlockVoicePlayback primes the graph with one silent sample.
            // Exclude precisely that known control buffer, not arbitrary PCM.
            if (!(samples.length === 1 && samples[0] === 0 && this.buffer.sampleRate === 22050)) {
              replySources.add(this)
              w.__generationPlayback.buffers.push(samples[Math.floor(samples.length / 2)])
            }
          }
          return start.apply(this, args)
        }
      }, { fallback })
      const sockets: import("@playwright/test").WebSocketRoute[] = []
      await page.routeWebSocket(/\/api\/voice\/pipecat\/ws/, socket => { sockets.push(socket) })
      const base = process.env.PIPECAT_HARNESS_URL ?? "http://127.0.0.1:8799"
      await page.goto("/e2e/voice-duplex?transport=pipecat&ws=" + encodeURIComponent(base))
      const h = page.getByTestId("voice-duplex-harness")
      const toggle = page.getByTestId("voice-duplex-start")
      await expect(h).toHaveAttribute("data-ready", "true")
      await toggle.click()
      await expect.poll(() => sockets.length).toBe(1)
      const ready = (s: import("@playwright/test").WebSocketRoute) => s.send(JSON.stringify({type:"session.ready",strict_audio_generation:true}))
      const audio = (s: import("@playwright/test").WebSocketRoute, reply_id: number | undefined, value: number) => {
        const pcm = Buffer.alloc(4800)
        for(let i=0;i<pcm.length;i+=2) pcm.writeInt16LE(value,i)
        s.send(JSON.stringify({type:"audio",reply_id,pcm16_b64:pcm.toString("base64"),sample_rate:24000,num_channels:1}))
      }
      const cut = (s: import("@playwright/test").WebSocketRoute, reply_id:number) => s.send(JSON.stringify({type:"speech.interrupted",reply_id}))
      const accepted = () => page.evaluate(fallback => {
        const m = (window as any).__generationPlayback
        return fallback ? m.buffers.length : m.worklet.filter((x:any)=>x.type==="pcm").length
      },fallback)
      const initial = await accepted()
      audio(sockets[0],1,8192)
      ready(sockets[0])
      await expect(h).toHaveAttribute("data-session-ready","true")
      expect(await accepted()).toBe(initial)
      audio(sockets[0],1,8192)
      await expect.poll(accepted).toBeGreaterThan(initial)
      for (const id of [1,2,3]) {
        await page.evaluate(async()=>await window.__voiceDuplexHarness?.suspendOutput?.())
        await expect.poll(()=>page.evaluate(()=>window.__voiceDuplexHarness?.outputState?.())).toBe("suspended")
        const before = await accepted()
        audio(sockets[0],id,8192)
        cut(sockets[0],id)
        audio(sockets[0],id,8192)
        audio(sockets[0],undefined,8192)
        audio(sockets[0],id+1,-8192)
        await expect(h).toHaveAttribute("data-interrupted-reply",String(id))
        await expect(h).toHaveAttribute("data-latest-audio-reply",String(id+1))
        expect(await accepted()).toBe(before)
        await page.evaluate(async()=>await window.__voiceDuplexHarness?.resumeOutput?.())
        await expect.poll(()=>page.evaluate(()=>window.__voiceDuplexHarness?.outputState?.())).toBe("running")
        await expect.poll(accepted).toBeGreaterThan(before)
        expect(await accepted()).toBe(before+1)
        if (fallback) {
          const last = await page.evaluate(() => (window as any).__generationPlayback.buffers.at(-1))
          expect(last).toBeLessThan(-0.1)
        } else {
          const last = await page.evaluate(() => (window as any).__generationPlayback.worklet.filter((x:any)=>x.type==="pcm").at(-1))
          expect(last.replyId).toBe(id+1)
        }
      }
      // Reply 4 is current. Old control and old PCM must not cut or replace
      // it. The final in-order PCM frame is a processing barrier for all
      // preceding WebSocket messages, rather than a timing-based absence check.
      const cuts = () => page.evaluate(fallback => {
        const m = (window as any).__generationPlayback
        return fallback ? m.stops : m.worklet.filter((x:any)=>x.type==="flush").length
      },fallback)
      const beforeStaleControl = await accepted()
      const beforeStaleCuts = await cuts()
      cut(sockets[0],3)
      audio(sockets[0],3,8192)
      audio(sockets[0],4,-8192)
      await expect.poll(accepted).toBe(beforeStaleControl+1)
      expect(await cuts()).toBe(beforeStaleCuts)
      await expect(h).toHaveAttribute("data-latest-audio-reply","4")
      if (fallback) {
        expect(await page.evaluate(() => (window as any).__generationPlayback.buffers.at(-1))).toBeLessThan(-0.1)
      } else {
        expect(await page.evaluate(() => (window as any).__generationPlayback.worklet.filter((x:any)=>x.type==="pcm").at(-1).replyId)).toBe(4)
      }
      const beforeReconnect = await accepted()
      await toggle.click()
      await expect(h).toHaveAttribute("data-active","false")
      await toggle.click()
      await expect.poll(()=>sockets.length).toBe(2)
      ready(sockets[1])
      audio(sockets[1],1,-8192)
      await expect.poll(accepted).toBeGreaterThan(beforeReconnect)
      const beforeDowngrade = await accepted()
      sockets[1].send(JSON.stringify({type:"session.ready",strict_audio_generation:false}))
      audio(sockets[1],2,8192)
      // Send a second ready to prove the fault is latched.
      ready(sockets[1])
      audio(sockets[1],99,8192)
      await expect(h).toHaveAttribute("data-latest-audio-reply","99")
      expect(await accepted()).toBe(beforeDowngrade)
    })
  }
})


test.describe("canonical PCM recovery over real WebSocket", () => {
  test.use({ bypassCSP: true })
  test("missing original PCM, duplicate recovery and late context fencing", async ({ page, request }) => {
    test.skip(process.env.VOICE_BROWSER_LIVE_PROVIDER === "1", "Synthetic fault injection only")
    const base = process.env.PIPECAT_HARNESS_URL ?? "http://127.0.0.1:8799"
    await page.goto(`/e2e/voice-duplex?transport=pipecat&ws=${encodeURIComponent(base)}`)
    const harness = page.getByTestId("voice-duplex-harness")
    await expect(harness).toHaveAttribute("data-transport", "pipecat")
    await expect(harness).toHaveAttribute("data-ready", "true")
    const before = await (await request.get(base + "/harness/state")).json()
    const result = await page.evaluate(async (base) => {
      const url = new URL("/api/voice/pipecat/ws?recovery_fault=1", base)
      url.protocol = url.protocol === "https:" ? "wss:" : "ws:"
      const ws = new WebSocket(url)
      const messages: any[] = []
      let completion: any
      const wait = async (predicate: () => boolean, label: string) => {
        const deadline = Date.now() + 20000
        while (!predicate()) {
          if (Date.now() >= deadline) throw new Error(label + ": " + JSON.stringify(messages.map(m => m.type)))
          await new Promise(resolve => setTimeout(resolve, 25))
        }
      }
      ws.onmessage = event => messages.push(JSON.parse(event.data))
      try {
        await wait(() => messages.some(m => m.type === "session.ready" && m.strict_audio_generation), "strict ready")
        // Feed the same deterministic PCM-triggered Flux path as the browser guard.
        const pcm = btoa(String.fromCharCode(...new Uint8Array(8000)))
        for (let i = 0; i < 4; i++) {
          ws.send(JSON.stringify({type:"audio", pcm16_b64:pcm, sample_rate:16000, num_channels:1}))
          await new Promise(resolve => setTimeout(resolve, 60))
        }
        await wait(() => !!messages.find(m => m.type === "assistant_turn.complete"), "completion")
        completion = messages.find(m => m.type === "assistant_turn.complete")
        if (!Number.isInteger(completion.reply_id) || !completion.connection_token) throw new Error("missing generation identity")
        const originalAudio = messages.filter(m => m.type === "audio").length
        const beforeRecovery = await (await fetch(new URL("/harness/state", base))).json()
        const invocationIds = (beforeRecovery.cognitive_invocations ?? []).map((row: any) => row.invocation_id)
        const beforeRows = beforeRecovery.conversation_messages
          .filter((row: any) => row.conversation_id === beforeRecovery.seeded_conversation_id)
          .map((row: any) => row.id).sort()
        const payload = JSON.stringify({type:"reply.recover", reply_id:completion.reply_id, connection_token:completion.connection_token})
        // The urgent completion may precede the downstream settlement fence.
        // Bounded duplicate requests exercise both early refusal and atomic reservation.
        const deadline = Date.now() + 12000
        while (!messages.some(m => m.type === "audio") && Date.now() < deadline) {
          ws.send(payload)
          ws.send(payload)
          await new Promise(resolve => setTimeout(resolve, 100))
        }
        await wait(() => messages.some(m => m.type === "audio"), "recovered PCM")
        ws.send(JSON.stringify({type:"interrupt"}))
        const isAck = (m: any) => m.type === "speech.interrupted" && m.reply_id === completion.reply_id
        await wait(() => messages.some(isAck), "authoritative cancellation acknowledgement")
        const ackIndex = messages.findIndex(isAck)
        // The test-only provider sends an additional identifiable PCM frame
        // after the server's cancellation fence, even if its generator stopped.
        let postCancelInjected = false
        const cancelDeadline = Date.now() + 10000
        while (Date.now() < cancelDeadline) {
          const state = await (await fetch(new URL("/harness/state", base))).json()
          if (state.recovery_post_cancel_injected === 1 && state.recovery_cancelled_reply === completion.reply_id) {
            postCancelInjected = true
            break
          }
          await new Promise(resolve => setTimeout(resolve, 50))
        }
        if (!postCancelInjected) throw new Error("post-cancel provider fault was not exercised")
        await new Promise(resolve => setTimeout(resolve, 600))
        const afterRecovery = await (await fetch(new URL("/harness/state", base))).json()
        const afterIds = (afterRecovery.cognitive_invocations ?? []).map((row: any) => row.invocation_id)
        const afterRows = afterRecovery.conversation_messages
          .filter((row: any) => row.conversation_id === beforeRecovery.seeded_conversation_id)
          .map((row: any) => row.id).sort()
        const audio = messages.filter(m => m.type === "audio")
        return {invocationIds, afterIds, beforeRows, afterRows,
          initialInvocations: (beforeRecovery.cognitive_invocations ?? []),
          originalAudio, count:audio.length, identities:audio.map(m=>m.reply_id), replyId:completion.reply_id,
          late:audio.some(m=>atob(m.pcm16_b64).includes(String.fromCharCode(127).repeat(32))),
          postCancelMarker:audio.some(m=>atob(m.pcm16_b64).includes(String.fromCharCode(85).repeat(32))),
          postAckAudio:messages.slice(ackIndex + 1).filter(m=>m.type==="audio" && m.reply_id===completion.reply_id).length,
          completions:messages.filter(m=>m.type==="assistant_turn.complete").length}
      } finally { ws.close() }
    }, base)
    expect(result.originalAudio).toBe(0)
    expect(result.count).toBeGreaterThan(0)
    expect(result.identities.every(id => id === result.replyId)).toBe(true)
    expect(result.late).toBe(false)
    expect(result.postCancelMarker).toBe(false)
    expect(result.postAckAudio).toBe(0)
    expect(result.completions).toBe(1)
    const after = await (await request.get(base + "/harness/state")).json()
    expect(after.recovery_original_calls).toBeGreaterThan(0)
    expect(after.recovery_synthesis_calls).toBe(1)
    expect(after.recovery_late_frames).toBeGreaterThan(0)
    expect(after.recovery_cancelled_reply).toBe(result.replyId)
    expect(after.recovery_post_cancel_injected).toBe(1)
    expect(result.afterIds).toEqual(result.invocationIds)
    expect(result.afterRows).toEqual(result.beforeRows)
    const initial = result.initialInvocations.slice((before.cognitive_invocations ?? []).length)
    expect(initial.length).toBeGreaterThan(0)
    expect(initial.filter((row: any) => !row.speculative).length).toBeLessThanOrEqual(1)
    const accepted = after.dispatch_events.filter((row: any) => row.stage === "context_accepted")
    expect(accepted).toHaveLength(1)
    expect((after.cognitive_invocations ?? []).map((row: any) => row.invocation_id)).toEqual(result.afterIds)
    const rows = after.conversation_messages.filter((row: any) => row.conversation_id === after.seeded_conversation_id)
    expect(rows.filter((row: any) => row.role === "assistant")).toHaveLength(2)
    expect(rows.filter((row: any) => row.role === "user")).toHaveLength(2)
  })
})


test("provider-free PCM keeps read-back approval scoped to the latest revision", async ({ browser, request, baseURL }, info) => {
  test.skip(process.env.VOICE_PCM_APPROVAL_FIXTURE !== "1", "Dedicated provider-free approval fixture")
  test.setTimeout(120_000)
  const { writeFile } = await import("node:fs/promises")
  const server = process.env.PIPECAT_HARNESS_URL ?? "http://127.0.0.1:8799"
  expect(await (await request.get(server + "/health")).json()).toMatchObject({
    mode: "synthetic", stt: "scripted_flux", approvalFixture: "1",
  })
  const context = await browser.newContext({ permissions: ["microphone"], bypassCSP: true })
  const page = await context.newPage()
  const state = async () => (await request.get(server + "/harness/state")).json()
  try {
    await page.addInitScript(() => {
      const Audio = window.AudioContext, Socket = window.WebSocket
      const wire = { text: "", messages: 0 }
      ;(window as any).__approvalWire = wire
      // The browser UI suppresses some control narration in its text view.
      // Read the genuine Voice socket event without substituting for audio.
      window.WebSocket = class extends Socket {
        constructor(url: string | URL, protocols?: string | string[]) {
          super(url, protocols ?? [])
          if (!String(url).includes("/api/voice/pipecat/ws")) return
          this.addEventListener("message", ({ data }) => {
            if (typeof data !== "string") return
            try {
              const event = JSON.parse(data)
              if (event.type === "assistant_text" && typeof event.delta === "string") {
                wire.text = (wire.text + event.delta).slice(-32768)
                wire.messages++
              }
            } catch { /* ignore non-protocol payloads */ }
          })
        }
      }
      let input: AudioContext | undefined
      let stream: MediaStreamAudioDestinationNode | undefined
      navigator.mediaDevices.getUserMedia = async constraints => {
        if (!constraints?.audio || constraints.video) throw Error("Synthetic PCM microphone only")
        input ??= new Audio()
        stream ??= input.createMediaStreamDestination()
        await input.resume()
        return stream.stream
      }
      ;(window as any).__approvalBurst = async () => {
        if (!input || !stream) throw Error("PCM microphone unavailable")
        await input.resume()
        const tone = input.createOscillator(), gain = input.createGain()
        gain.gain.value = 0.16
        tone.frequency.value = 440
        tone.connect(gain).connect(stream)
        tone.start()
        tone.stop(input.currentTime + 0.6)
        tone.onended = () => { tone.disconnect(); gain.disconnect() }
      }
    })
    const q = new URLSearchParams({ transport: "pipecat", ws: server, playback: "pcm",
      speechFixture: "1", frameWitness: "1" })
    await page.goto(baseURL + "/e2e/voice-duplex?" + q)
    const h = page.getByTestId("voice-duplex-harness")
    await expect(h).toHaveAttribute("data-ready", "true")
    const start = page.getByTestId("voice-duplex-start")
    await start.click()
    await expect(h).toHaveAttribute("data-session-ready", "true", { timeout: 20_000 })
    await page.getByTestId("acoustic-capture-start").click()
    await expect(page.getByTestId("acoustic-capture-stop")).toBeEnabled()
    const burst = () => page.evaluate(() => (window as any).__approvalBurst())
    const audible = () => page.evaluate(() => window.__voiceDuplexHarness?.renderedAudibleBlocks?.() ?? 0)
    const wireText = () => page.evaluate(() => (window as any).__approvalWire.text as string)
    for (const [i, recipient] of ["old@example.test", "current@example.test"].entries()) {
      const before = await audible()
      await burst()
      await expect.poll(wireText, { timeout: 20_000 }).toContain(recipient)
      await expect.poll(audible).toBeGreaterThan(before)
      await expect(h).toHaveAttribute("data-presence", "listening", { timeout: 20_000 })
      const step = await state()
      expect(step.approval_pcm_turns).toBe(i + 1)
      expect(step.approval_handoffs).toEqual([])
    }
    const before = await audible()
    await burst()
    await expect.poll(wireText, { timeout: 20_000 }).toContain("No write was made")
    await expect.poll(audible).toBeGreaterThan(before)
    const observed = await state()
    expect(observed.approval_pcm_turns).toBe(3)
    expect(observed.approval_pcm_samples).toBeGreaterThan(16000)
    expect(new Set(observed.approval_revisions).size).toBe(2)
    expect(observed.approval_handoffs).toEqual([{ query: "yes", approvalId: observed.approval_revisions[1] }])
    await page.getByTestId("acoustic-capture-stop").click()
    await start.click()
    await expect(h).toHaveAttribute("data-active", "false")
    await writeFile(info.outputPath("pcm-approval-browser.json"), JSON.stringify({
      sourceSha: process.env.GITHUB_SHA, browser: browser.version(), providerMode: "synthetic",
      pcmTurns: observed.approval_pcm_turns, sampleCount: observed.approval_pcm_samples,
      readBacksBeforeHandoff: 2, currentRevisionHandoffs: observed.approval_handoffs.length,
      coreWriteExercised: false,
    }, null, 2))
  } catch (error) {
    const snapshot = await state().catch(() => ({}))
    const client = await page.evaluate(() => ({
      wireMessages: (window as any).__approvalWire?.messages ?? 0,
      audibleBlocks: window.__voiceDuplexHarness?.renderedAudibleBlocks?.() ?? 0,
    })).catch(() => ({}))
    await writeFile(info.outputPath("pcm-approval-browser.json"), JSON.stringify({
      sourceSha: process.env.GITHUB_SHA, providerMode: "synthetic", coreWriteExercised: false,
      pcmTurns: snapshot.approval_pcm_turns, handoffs: snapshot.approval_handoffs?.length,
      client, error: String(error).slice(0, 800),
    }, null, 2))
    throw error
  } finally {
    await context.close()
  }
})

const matchedModes = process.env.VOICE_MATCHED_OFFLINE === "1" ? ["offline"] as const : ["live"] as const
for (const mode of matchedModes) {
  test(`matched ${mode} playback evidence`, async ({ browser, request, baseURL }, info) => {
    const offline = mode === "offline"
    test.skip(process.env[`VOICE_MATCHED_${mode.toUpperCase()}`] !== "1", "Isolated matched opt-in only")
    const scripted = ["matched offline old reply", "matched offline next reply"]
    test.setTimeout(45 * 60 * 1000)
    const { readFile, writeFile } = await import("node:fs/promises")
    const { randomBytes, createHash } = await import("node:crypto")
    const { attributeRenderedVoice } = await import("../backend/tests/e2e/attribute_rendered_voice.mjs")
    const required = (k:string) => {
      const v=process.env[k]
      if(!v)throw Error("Missing matched run configuration: "+k)
      return v
    }
    const speech=offline ? scripted.map(text=>Buffer.from(text)) : await Promise.all(["VOICE_MATCHED_OLD_WAV","VOICE_MATCHED_NEXT_WAV"]
      .map(k=>readFile(required(k))))
    const digest=createHash("sha256")
    for(const clip of speech)digest.update(String(clip.length)+":").update(clip)
    const pins={sourceSha:required("GITHUB_SHA"),fixtureDigest:digest.digest("hex"),
      deepgramModel:offline?null:required("VOICE_MATCHED_FLUX_MODEL"),elevenlabsModel:offline?null:required("VOICE_BROWSER_MODEL"),
      elevenlabsVoice:offline?null:required("VOICE_BROWSER_CANDIDATE_ID"),pipecatVersion:required("VOICE_MATCHED_PIPECAT_VERSION"),
      browserBuild:browser.version(),networkProfile:"isolated-loopback",trigger:"after-rendered-old-reply",
      measurement:"same-clock-interrupt-to-last-old-rendered-sample",providerMode:offline?"scripted-provider-free":"live-deepgram-elevenlabs"}
    const harness=process.env.PIPECAT_HARNESS_URL ?? "http://127.0.0.1:8799"
    expect(await (await request.get(harness+"/health")).json()).toMatchObject({mode:offline?"matched_offline":"live",stt:offline?"scripted_flux":"live_flux"})
    const pcmDevelopmentOnly = process.env.VOICE_PCM_DEVELOPMENT_ONLY === "1"
    if (pcmDevelopmentOnly && (!offline || process.env.VOICE_MATCHED_LIVE === "1" ||
        process.env.VOICE_BROWSER_LIVE_PROVIDER === "1" || process.env.VOICE_BROWSER_LIVE_FLUX === "1"))
      throw Error("PCM development gate is provider-free only")
    const results:Record<string,unknown[]>={native:[],pcm:[]}
    for(let repeat=1;repeat<=(offline?6:20);repeat++){
      for(const arm of pcmDevelopmentOnly?["pcm"]:repeat%2?["native","pcm"]:["pcm","native"]){
        const context=await browser.newContext({ permissions:["microphone"], bypassCSP:true })
        const page=await context.newPage()
        const captureId=randomBytes(16).toString("hex")
        try {
          if(!offline)await page.addInitScript(({clips})=>{
            const Original=window.AudioContext
            let ctx:AudioContext|undefined, dest:MediaStreamAudioDestinationNode|undefined
            navigator.mediaDevices.getUserMedia=async constraints=>{
              if(!constraints?.audio||constraints.video)throw Error("Audio fixture only")
              ctx ??= new Original()
              dest ??= ctx.createMediaStreamDestination()
              await ctx.resume()
              return dest.stream
            }
            ;(window as any).__playMatchedSpeech=async(i:number)=>{
              if(!ctx||!dest)throw Error("Speech fixture microphone not connected")
              const bytes=Uint8Array.from(atob(clips[i]),x=>x.charCodeAt(0))
              const node=ctx.createBufferSource()
              node.buffer=await ctx.decodeAudioData(bytes.buffer)
              node.connect(dest)
              node.onended=()=>node.disconnect()
              node.start()
            }
          },{clips:speech.map(b=>b.toString("base64"))})
          const q=new URLSearchParams({transport:"pipecat",ws:harness,playback:arm,
            frameWitness:"1",replyReference:captureId})
          if(offline)q.set("offlineTrigger","1")
          else q.set("speechFixture","1")
          if(arm==="native")q.set("nativeActivation","muted-element")
          await page.goto(baseURL+"/e2e/voice-duplex?"+q)
          const h=page.getByTestId("voice-duplex-harness"), toggle=page.getByTestId("voice-duplex-start")
          await expect(h).toHaveAttribute("data-ready","true")
          await toggle.click()
          await expect(h).toHaveAttribute("data-session-ready","true")
          await page.getByTestId("acoustic-capture-start").click()
          await expect(page.getByTestId("acoustic-capture-stop")).toBeEnabled()
          const submit = (i:number) => offline
            ? page.evaluate(text=>window.__voiceDuplexHarness?.submitFinal(text),scripted[i])
            : page.evaluate(index=>(window as any).__playMatchedSpeech(index),i)
          const verifyNativeActivation = async () => {
            if(arm!=="native")return
            await expect(page.getByTestId("native-receiver-activation")).toHaveJSProperty("muted",true)
            await expect(page.getByTestId("native-receiver-activation")).toHaveJSProperty("paused",false)
          }
          if(offline) {
            await verifyNativeActivation()
            await expect(h).toHaveAttribute("data-interruption-events","0")
            await page.evaluate(()=>window.__voiceDuplexHarness?.armRenderedCut?.())
          }
          await submit(0)
          if(!offline) {
            await expect.poll(()=>page.evaluate(()=>window.__voiceDuplexHarness?.renderedAudibleBlocks?.() ?? 0),{timeout:12000}).toBeGreaterThanOrEqual(12)
            await verifyNativeActivation()
            await page.getByTestId("voice-duplex-interrupt").click()
          }
          await expect.poll(async()=>Number(await h.getAttribute("data-interrupted-reply")),{timeout:10000}).toBeGreaterThanOrEqual(0)
          const done=async()=>Number(await h.getAttribute("data-turn-complete-messages") ?? 0)
          const before=await done()
          const audibleBeforeNext=offline
            ? await page.evaluate(()=>window.__voiceDuplexHarness?.renderedAudibleBlocks?.() ?? 0) : 0
          await submit(1)
          await expect.poll(done,{timeout:15000}).toBeGreaterThan(before)
          // The native fixture taps MediaStream audio, not the browser PCM
          // player whose activity drives the existing presence watchdog.
          // Use the render witness for this synthetic native path only.
          if(!offline || arm==="pcm")await expect(h).toHaveAttribute("data-presence","listening",{timeout:15000})
          if(offline) {
            const cancelled=await h.getAttribute("data-interrupted-reply")
            await expect.poll(()=>page.evaluate(()=>window.__voiceDuplexHarness?.renderedAudibleBlocks?.() ?? 0))
              .toBeGreaterThanOrEqual(audibleBeforeNext+155)
            // Do not stop mid-reply and accidentally present a truncated
            // audible window as complete continuity evidence.
            await expect.poll(()=>page.evaluate(()=>window.__voiceDuplexHarness?.renderedQuietMs?.() ?? 0))
              .toBeGreaterThanOrEqual(100)
            await expect(h).toHaveAttribute("data-interruption-events","1")
            await expect(h).toHaveAttribute("data-interrupted-reply",cancelled!)
          }
          await page.getByTestId("acoustic-capture-stop").click()
          const link=page.getByRole("link",{name:"Save timing manifest"})
          await expect(link).toBeVisible()
          const manifest=await link.evaluate(async el=>(await fetch((el as HTMLAnchorElement).href)).json())
          await toggle.click()
          await expect(h).toHaveAttribute("data-active","false")
          let reference:any
          await expect.poll(async()=>{
            const res=await request.get(harness+"/harness/reply-reference/"+captureId)
            if(res.ok())reference=await res.json()
            return res.status()
          }).toBe(200)
          if(offline)await writeFile(info.outputPath(`${arm}-capture-${repeat}.json`),
            JSON.stringify({witness:manifest.renderWitness,reference}))
          const result=attributeRenderedVoice(manifest.renderWitness,reference,{fixtureEdgeSplits:offline})
          if(result.oldAfterNew)throw Error("Old audio after replacement onset")
          if(offline) {
            for(const identity of ["old","next"]) {
              const frames=result.windows.map((w:{identity:string},i:number)=>w.identity===identity?i:-1)
                .filter((i:number)=>i>=0)
              expect(frames.length,identity+" audible windows").toBeGreaterThanOrEqual(4)
              expect(frames.at(-1)!-frames[0]+1,identity+" continuity").toBe(frames.length)
            }
          }
          results[arm].push({repeat,sampleRate:result.sampleRate,interruptResidualMs:result.interruptResidualMs,
            oldReplyAudiblyStarted:true,nextReplyAudiblyStarted:true,
            cancelledReplyId:manifest.renderWitness.cancelledReplyId,clockAllowanceMs:result.clockAllowanceMs,
            ...(offline?{continuityGaps:0,falseCuts:0}:{})})
        } catch(error) {
          const diagnostic=await page.evaluate(()=>{
            const h=window.__voiceDuplexHarness
            return h && {sessionReady:h.sessionReady,lastError:h.lastError,
              audibleBlocks:h.renderedAudibleBlocks?.(),interruptionEvents:h.interruptionEvents}
          }).catch(()=>undefined)
          results[arm].push({repeat,error:String(error),diagnostic})
        }
        finally {
          await context.close()
          await writeFile(info.outputPath(arm+`-matched-${mode}.json`),JSON.stringify({...pins,
            path:arm==="native"?"native-webrtc":"gravitre-pcm",pcmDevelopmentOnly,trials:results[arm]},null,2))
        }
      }
      // Capture every offline pair, but stop spending on the first live failure.
      if(!offline && Object.values(results).some(rows=>rows.some(row=>"error" in (row as object))))break
    }
    const measurements=Object.values(results).flat() as Array<{interruptResidualMs?:number;error?:string}>
    expect(measurements.filter(row=>row.error)).toEqual([])
    expect(measurements).toHaveLength(pcmDevelopmentOnly?6:offline?12:40)
    expect(measurements.filter(row=>!(row.interruptResidualMs!<=300))).toEqual([])
  })
}
