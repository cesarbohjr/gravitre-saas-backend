# Voice speaker echo and directed overlap screen

This is a diagnostic, not QA06, the 300 ms acceptance gate, or a provider test.
Run the [analyzer](analyze-voice-acoustic-pairs.mjs) on JSON shaped like the
[negative-control fixtures](analyze-voice-acoustic-pairs.test.mjs). A successful
read only means measurements are comparable and scored; it does not make the
result eligible for promotion.

1. Predeclare the protocol and hash it before recording. Hold the assistant
   utterance and gain, browser, playback API, and physical route constant
   across the four arms per pair. Record requested and effective capture
   settings separately; the analyzer requires the latter. Browser track
   latency, when exposed, is a setting in seconds, not measured playout.
2. On a speakerphone, collect echo-only and directed overlap with the same
   playback stimulus, for both existing behavior and the isolated candidate.
   Repeat with a headset as a control. The directed reference is a separate
   near-end source; the echo-only label must not come from the detector under
   test. Freeze which stimuli are held out before tuning. Do not use customer
   calls. Keep consented fixture material local and retain only hashes and
   timing/status evidence in CI.
3. Use continuous same-clock source and rendered-output evidence. Tie
   provisional duck, rendered attenuation, restored output, confirmed hard
   cutoff, replacement and underlying work state to the original reply/session.
   Freeze the physical output threshold and observation window in the
   protocol; an absent event is null, not zero. Do not use control receipts as
   substitutes for rendered attenuation or cutoff.
4. Report false ducks, audible dips, false hard cuts, missed directed cuts,
   replacement, and recovery separately. Before live acceptance, also test
   backchannels, coughs, side talk and varied environments, and run the
   unchanged full continuity and governance matrix. This first paired screen
   deliberately covers only the two matched acoustic contrasts.
