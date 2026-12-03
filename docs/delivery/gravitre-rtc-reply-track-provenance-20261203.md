# Synthetic RTC reply-track provenance experiment

This runs two real, browser-only peer connections in each arm. Chromium is
configured with Opus only, local ICE, and no external servers. The split arm
negotiates distinct reply tracks in advance. It changes which verified
MediaStreamTrack connects to the measured WebAudio bus using a scheduled gain
switch. The control routes both reply tones through one negotiated track.
For 100 ms after the cut the old sender continues emitting audio in both arms;
this deliberate routing stress is not a claim to reproduce codec carryover
or production network latency. Both arms must play that first reply before
the cut and the second reply afterward.

The receipt binds the locally trusted sender track to a negotiated MID and to
the receiver's track ID, Opus SSRC and nonzero RTP receipt. The separate
per-track and bus audio taps must demonstrate that the retired path still
received the old tone while the bus no longer qualified for that tone.
The shared control must show that the old signal was observable. The output
includes fixed-window measurements but not PCM. This establishes only
synthetic track-to-bus attribution, not encoded-packet-to-sample identity,
NetEQ concealment identity, native HTML audio output, or physical-device
acceptance. No existing Voice gates or runtime are modified.

```sh
npm --prefix backend/tests/e2e ci
backend/tests/e2e/node_modules/.bin/playwright install chromium
node backend/tests/e2e/run_rtc_reply_track_provenance.mjs rtc-reply-track-provenance.json
```

A local Chrome for Testing 131 smoke run reached the real browser but gathered
zero ICE candidates in this command sandbox (OS network interface enumeration
via netlink is denied). It did not establish a connection and is not a
measurement result. The isolated hosted job provides an independent local
loopback environment. Do not promote any Voice work based on this fixture.
