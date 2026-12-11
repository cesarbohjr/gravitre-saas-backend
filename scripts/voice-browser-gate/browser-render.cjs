'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

async function main() {
  const root = fs.realpathSync(process.argv[2]);
  const pkg = require(path.join(root, 'package.json'));
  assert.equal(pkg.name, 'playwright-core');
  assert.equal(pkg.version, '1.61.1');
  const {chromium} = require(root);
  const executable = chromium.executablePath();
  assert(executable.includes('chromium-1228/'), 'full Chromium r1228 required');
  fs.accessSync(executable, fs.constants.X_OK);
  const browser = await chromium.launch({executablePath: executable, headless:true,
    args:['--autoplay-policy=no-user-gesture-required','--allow-loopback-in-peer-connection']});
  try {
    assert.equal(browser.version(), '149.0.7827.55');
    const page = await browser.newPage();
    await page.route('**/*', route => route.request().url() === 'http://localhost/'
      ? route.fulfill({contentType:'text/html', body:'<!doctype html><title>Private loopback</title>'})
      : route.abort());
    await page.goto('http://localhost/');
    const evidence = await page.evaluate(async () => {
      const ac = new AudioContext();
      await ac.resume();
      const a = new RTCPeerConnection({iceServers:[]}), b = new RTCPeerConnection({iceServers:[]});
      const sleep = ms => new Promise(r => setTimeout(r,ms));
      const until = async predicate => {
        for(let i=0;i<200;i++){if(predicate())return;await sleep(25)}
        throw Error('phase timed out');
      };
      async function gather(pc, description) {
        await pc.setLocalDescription(description);
        await until(()=>pc.iceGatheringState==='complete');
        return pc.localDescription;
      }
      const dest = ac.createMediaStreamDestination(), osc = ac.createOscillator(), gain = ac.createGain();
      gain.gain.value=0;osc.connect(gain).connect(dest);osc.start();
      const track=dest.stream.getAudioTracks()[0];a.addTrack(track,dest.stream);
      let remote;
      b.ontrack=e=>{remote=e.track};
      await b.setRemoteDescription(await gather(a,await a.createOffer()));
      await a.setRemoteDescription(await gather(b,await b.createAnswer()));
      await until(()=>remote && b.connectionState==='connected');
      const receivedStream = new MediaStream([remote]);
      const playout = document.createElement('audio');
      playout.muted = true;
      playout.srcObject = receivedStream;
      document.body.append(playout);
      await playout.play();
      const input=ac.createMediaStreamSource(receivedStream);
      const analyser=ac.createAnalyser();analyser.fftSize=2048;analyser.smoothingTimeConstant=0;
      const mute=ac.createGain();mute.gain.value=0;input.connect(analyser).connect(mute).connect(ac.destination);
      const bins=new Float32Array(analyser.frequencyBinCount);
      const peak=()=>{analyser.getFloatFrequencyData(bins);let k=0;
        for(let j=1;j<bins.length;j++)if(bins[j]>bins[k])k=j;
        return {hz:k*ac.sampleRate/analyser.fftSize,db:bins[k]};};
      await sleep(200);if(peak().db>-65)throw Error('unexpected baseline signal');
      const phases=[];
      for(const hz of [440,880]){
        osc.frequency.value=hz;gain.gain.value=0.2;
        try {
          await until(()=>{const p=peak();return p.db>-45 && Math.abs(p.hz-hz)<40});
        } catch (err) {
          const inbound=[...(await b.getStats()).values()].find(s=>s.type==='inbound-rtp' && s.kind==='audio');
          throw new Error(JSON.stringify({phase:'receiver-tone', expectedHz:hz, peak:peak(),
            completedPhases:phases, context:ac.state, track:remote.readyState, muted:remote.muted,
            packetsReceived:inbound?.packetsReceived, totalAudioEnergy:inbound?.totalAudioEnergy}), {cause:err});
        }
        phases.push({sourceHz:hz,receiverPeakHz:peak().hz,contextSeconds:ac.currentTime});
      }
      const stats=await b.getStats(), transport=[...stats.values()].find(s=>s.type==='transport'&&s.selectedCandidatePairId);
      const pair=stats.get(transport?.selectedCandidatePairId);
      if(!pair || pair.state!=='succeeded')throw Error('missing selected ICE pair');
      const candidateTypes=[pair.localCandidateId,pair.remoteCandidateId].map(id=>stats.get(id)?.candidateType);
      if(candidateTypes.some(t=>t!=='host'))throw Error('expected local host candidates');
      const audio=[...stats.values()].find(s=>s.type==='inbound-rtp'&&s.kind==='audio');
      if(!(audio?.packetsReceived>0 && phases[1].contextSeconds>phases[0].contextSeconds))throw Error('missing delivery or render clock');
      const result={phases,candidateTypes,packetsReceived:audio.packetsReceived,contextSampleRate:ac.sampleRate};
      playout.pause();playout.srcObject=null;playout.remove();a.close();b.close();osc.stop();await ac.close();return result;
    });
    console.log(JSON.stringify({scope:'same-browser synthetic RTC receiver Web Audio graph',browser:browser.version(),playwright:pkg.version,...evidence}));
  } finally {await browser.close()}
}
main().catch(e=>{console.error(e.message);process.exitCode=1});
