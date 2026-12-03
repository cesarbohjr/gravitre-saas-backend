import { readFileSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || 'playwright')
const worklet = readFileSync(new URL('./reference-measurement-worklet.js', import.meta.url))
const server = createServer((req, res) => {
  if (req.url === '/measurement.js') {
    res.writeHead(200, { 'content-type': 'text/javascript' }).end(worklet)
  } else res.writeHead(200, { 'content-type': 'text/html' }).end('<!doctype html><title>RTC track provenance</title>')
})
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
let browser
const trials = []
const baselineOnly = process.env.RTC_BASELINE_ONLY === '1'
const count = baselineOnly ? 1 : 10

try {
  browser = await chromium.launch({ executablePath:process.env.CHROMIUM_EXECUTABLE,
    args:['--autoplay-policy=no-user-gesture-required','--allow-loopback-in-peer-connection','--disable-features=WebRtcHideLocalIpsWithMdns'] })
  const page = await browser.newPage()
  await page.goto('http://127.0.0.1:' + server.address().port)
  for (let repeat = 1; repeat <= count; repeat++) {
    const arms = []
    for (const split of repeat % 2 ? [false, true] : [true, false]) {
      arms.push(await page.evaluate(async ({split,baselineOnly}) => {
        const src = new RTCPeerConnection({ iceServers: [] })
        const sink = new RTCPeerConnection({ iceServers: [] })
        const ctx = new AudioContext({ sampleRate: 48000 })
        const pending = []
        const transfers = []
        const tracks = new Map()
        const wait = ms => new Promise(r => setTimeout(r, ms))
        const stats = async pc => {
          const report = await pc.getStats()
          return [...report.values()]
            .filter(s => s.kind === 'audio' && ['inbound-rtp','outbound-rtp'].includes(s.type))
            .map(({ssrc,mid,trackIdentifier,packetsSent,packetsReceived,concealedSamples,codecId}) =>
              ({ssrc,mid,trackIdentifier,packetsSent,packetsReceived,concealedSamples,codec:report.get(codecId)?.mimeType}))
        }
        function pipe(from, to) {
          from.onicecandidate = ({candidate}) => {
            if (candidate) pending.push({to,candidate})
          }
        }
        const bind = async () => {
          for (const {to,candidate} of pending.splice(0)) transfers.push(to.addIceCandidate(candidate))
          await Promise.all(transfers)
        }
        const buffers = []
        const elements = []
        const clockFloor = ctx.createConstantSource()
        clockFloor.offset.value = 0
        let startFrame = null, traceError = null, truncated = false
        function checkTrace() {
          const invalid = buffers.flatMap((rows, tap) => rows.flatMap((row, idx) =>
            row.sampleRate !== 48000 || row.startFrame !== startFrame + idx * 480 ||
              row.endFrameExclusive - row.startFrame !== 480
              ? [{tap,idx,start:row.startFrame,expected:startFrame + idx * 480}] : []))
          if (traceError || invalid.length || truncated || buffers.some(rows=>!rows.length))
            throw Error('Incomplete audio-clock trace: '+JSON.stringify({traceError,invalid:invalid.slice(0,5),truncated}))
        }
        function armTaps(nodes) {
          // Arm ahead on the same AudioContext clock, not independent port
          // delivery or render callbacks. The 150ms setup lead is NOT latency.
          startFrame = Math.ceil((ctx.currentTime + .150) * ctx.sampleRate / 480) * 480
          const meter = new AudioWorkletNode(ctx, 'reference-aligned-measurement', {
            numberOfInputs: nodes.length, numberOfOutputs: 1, outputChannelCount: [1],
            channelCount: 1, channelCountMode: 'explicit', processorOptions: {startFrame,taps:nodes.length},
          })
          buffers.push(...nodes.map(()=>[]))
          meter.port.onmessage = ({data}) => {
            if (data.type === 'clock-error') { traceError = data; return }
            if (data.type !== 'aligned-bin' || data.rows?.length !== buffers.length) {
              traceError = {reason:'malformed aligned row'}; return
            }
            if (buffers[0].length >= 800) { truncated=true; return }
            data.rows.forEach((row,i)=>buffers[i].push(row))
          }
          const discard = ctx.createGain()
          discard.gain.value = 0
          // The zero floor keeps passive inputs clocked; the measured bus and
          // its routing aren't modified. Missing render frames still fail.
          nodes.forEach((node,i)=>{ clockFloor.connect(meter,0,i); node.connect(meter,0,i) })
          meter.connect(discard).connect(ctx.destination)
          return buffers
        }
        const tone = (hz, dest, value) => {
          const osc = ctx.createOscillator(), g = ctx.createGain()
          osc.frequency.value = hz
          g.gain.value = value
          osc.connect(g).connect(dest)
          osc.start()
          return g.gain
        }
        let stage = 'setup'
        try {
          pipe(src,sink); pipe(sink,src)
          sink.ontrack = ({track,transceiver}) => tracks.set(transceiver.mid, track)
          await ctx.audioWorklet.addModule('/measurement.js')
          await ctx.resume()
          clockFloor.start()
          const bus = ctx.createGain()
          const old = ctx.createMediaStreamDestination()
          const next = split ? ctx.createMediaStreamDestination() : old
          const firstTone = tone(1100,old,.2), secondTone = tone(1700,next,0)
          const destinations = split ? [old,next] : [old]
          const transceivers = destinations.map(d => {
            const tx = src.addTransceiver(d.stream.getAudioTracks()[0], { direction: 'sendonly', streams: [d.stream] })
            const codecs = RTCRtpSender.getCapabilities('audio').codecs.filter(c=>c.mimeType.toLowerCase()==='audio/opus')
            if (codecs.length !== 1) throw Error('Opus unavailable')
            tx.setCodecPreferences(codecs)
            return tx
          })
          stage='negotiate'
          await src.setLocalDescription(await src.createOffer())
          await sink.setRemoteDescription(src.localDescription)
          await sink.setLocalDescription(await sink.createAnswer())
          await src.setRemoteDescription(sink.localDescription)
          for(let i=0;i<150 && (src.connectionState!=='connected'||sink.connectionState!=='connected');i++){
            await bind(); await wait(20)
          }
          if(src.connectionState!=='connected'||sink.connectionState!=='connected') throw Error('ICE failed: '+[src.connectionState,sink.connectionState,src.iceGatheringState,sink.iceGatheringState,transfers.length].join(','))
          stage='bind'
          const routes = await Promise.all(transceivers.map(async tx => {
            const track = tracks.get(tx.mid)
            if (!track || track.id !== tx.sender.track.id || track.readyState !== 'live') throw Error('Unbound audio route')
            // The already-working native reference fixture explicitly starts
            // an HTMLMediaElement before constructing its WebAudio receiver tap.
            // Do not allow that activation element to bypass the measured bus.
            const stream = new MediaStream([track])
            const element = document.createElement('audio')
            element.srcObject = stream
            element.volume = 0
            elements.push(element)
            document.body.append(element)
            await Promise.race([element.play(), wait(2000).then(() => { throw Error('Receiver activation timeout') })])
            element.muted = true
            const input = ctx.createMediaStreamSource(stream)
            const route = ctx.createGain()
            route.gain.value = 0
            input.connect(route).connect(bus)
            return { input,route,mid:tx.mid,trackId:track.id }
          }))
          if (new Set(routes.map(r=>r.trackId)).size !== routes.length) throw Error('Unbound track cardinality')
          // Do not start measuring the bus during ICE negotiation. Attach
          // all passive meters to the completed graph in the same JS turn.
          const [output,...witnesses] = armTaps([bus,...routes.map(r=>r.input)])
          routes.forEach((r,i)=>{ r.witness = witnesses[i] })
          routes[0].route.gain.value = 1
          stage='baseline'
          const qualifiesOld = w => w.oldEnergy>.015 && w.oldEnergy>2*w.newEnergy
          const qualifiesNext = w => w.newEnergy>.015 && w.newEnergy>2*w.oldEnergy
          for(let i=0;i<100 && (output.filter(qualifiesOld).length<20 ||
              routes[0].witness.filter(qualifiesOld).length<20);i++) await wait(20)
          const observed = output.filter(qualifiesOld).length
          if(observed<20) throw Error('No played first tone')
          checkTrace()
          if (baselineOnly) {
            const received = routes[0].witness.filter(qualifiesOld).length
            if (received<20) throw Error('No witnessed first tone')
            return {split,baselinePassed:true,oldBusBins:observed,oldWitnessBins:received,
              startFrame, firstFrames:buffers.map(rows=>rows[0].startFrame),
              measuredBins:buffers.map(rows=>rows.length)}
          }
          stage='cut'
          const cut = ctx.currentTime+.050
          if(split){
            routes[0].route.gain.setValueAtTime(0,cut)
            routes[1].route.gain.setValueAtTime(1,cut)
          }
          // Retired generation still emits RTP audio after interruption in both arms.
          firstTone.setValueAtTime(0,cut+.100)
          secondTone.setValueAtTime(.2,cut)
          secondTone.setValueAtTime(0,cut+1)
          await wait(1450)
          stage='reconcile'
          const cutFrame=Math.ceil(cut*ctx.sampleRate)
          checkTrace()
          const after=output.filter(w=>w.startFrame>=cutFrame)
          const replacement=after.filter(qualifiesNext)
          const leaked=after.filter(w=>w.oldEnergy>.015)
          const retained=routes[0].witness.filter(w=>w.startFrame>=cutFrame&&qualifiesOld(w))
          if(replacement.length<30 || retained.length<3 || !split&&leaked.length<3) throw Error('Missing post-cut stimulus')
          if(split && routes[1].witness.filter(w=>w.startFrame>=cutFrame && qualifiesNext(w)).length<30)
            throw Error('Replacement route was not witnessed')
          const outboundGroups = await Promise.all(transceivers.map(async tx =>
            (await stats(tx.sender)).map(row => ({ ...row, senderMid:tx.mid, senderTrackId:tx.sender.track.id }))))
          const outbound = outboundGroups.flat()
          const inbound = await stats(sink)
          for(const r of routes){
            const rx=inbound.filter(x=>x.trackIdentifier===r.trackId&&x.mid===r.mid)
            if(rx.length!==1||rx[0].packetsReceived<=0||rx[0].codec?.toLowerCase()!=='audio/opus'||outbound.filter(x=>x.ssrc===rx[0].ssrc&&x.senderMid===r.mid&&x.senderTrackId===r.trackId&&x.codec?.toLowerCase()==='audio/opus').length!==1)
              throw Error('SSRC/track ledger did not reconcile')
          }
          return {split,cutFrame, firstReplacementMs:(replacement[0].startFrame-cutFrame)/48,
            oldAfterCutBins:leaked.length, exposedRetiredRouteBins:retained.length,
            maxSecondGapMs:Math.max(0,...replacement.slice(1).map((w,i)=>(w.startFrame-replacement[i].endFrameExclusive)/48)),
            routes:routes.map(({mid,trackId,witness})=>({mid,trackId,witness})),outbound,inbound,output}
        } catch(error) {
          return {split,error:String(error),stage,startFrame,traceError,rows:buffers.map(x=>x.length),
            peaks:buffers.map(x=>({old:Math.max(0,...x.map(w=>w.oldEnergy)),rms:Math.max(0,...x.map(w=>w.rms))})),
            inbound:await stats(sink).catch(()=>[]),outbound:await stats(src).catch(()=>[]),
            media:elements.map(x=>({paused:x.paused,muted:x.muted,readyState:x.readyState}))}
        } finally {
          for (const element of elements) {
            element.pause()
            element.srcObject = null
            element.remove()
          }
          src.close();sink.close();await ctx.close()
        }
      },{split,baselineOnly}))
    }
    trials.push({repeat,arms})
    console.error(JSON.stringify({repeat,arms:arms.map(({split,error,stage,rows,firstReplacementMs,oldAfterCutBins,maxSecondGapMs})=>({split,error,stage,rows,firstReplacementMs,oldAfterCutBins,maxSecondGapMs}))}))
  }
} finally {
  await browser?.close()
  await new Promise(resolve=>server.close(resolve))
  writeFileSync(process.argv[2] || 'rtc-reply-track-provenance.json', JSON.stringify({
    sourceSha:process.env.GITHUB_SHA ?? null, chromium:browser?.version(), syntheticOnly:true, baselineOnly,
    promotionEligible:false, provenance:'isolated-negotiated-track-to-WebAudio-bus (not per encoded frame or physical output)', trials
  },null,2)+'\n')
}
if(trials.length!==count || trials.some(t=>t.arms.some(a=>a.error ||
    (baselineOnly ? !a.baselinePassed : a.split&&a.oldAfterCutBins!==0)))) process.exitCode=1
