# Native receiver callback-gap calibration

This is a parallel diagnostic, not a change to playback or an acceptance decision. The native legacy gate keeps the same 1,024-frame callback block, Hann tone predicate, thresholds and comparisons.

The calibration feeds a known 1,700 Hz mono signal with exact inserted zero-sample spans through the same tone estimator as the browser reference. A centered 15 ms gap makes one 21.33 ms callback block fail the tone predicate despite nonzero RMS (0.0653). Across 64 positions, a true 15 ms gap produced 52 zero readings and 12 one-block readings. In this sweep, 5 ms and 10 ms gaps produced zero readings at all 64 positions. The callback measure is not a precise silence clock.

The exact historical [paired artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46997488305/artifacts/15668171915) for `fb312ba6ce1fb7f443a01b244480684b7f9c510d` replayed all 40 trials. Neither control trial with the largest measurements nor any other control had a skipped-tone block between its worst-gap boundaries. In eight gated trials the worst gap contained one below-threshold block. Each of the two 24 ms cases breaks down as 21.33 ms from one below-threshold block (RMS about 0.066) and 2.67 ms of callback timing residual. This matches the scale of the calibration effect but does not prove the original silence started or ended at the same frames as the probe. The previous same-clock comparison saw at most 5 ms of downstream-only missing tone in those largest cases, with up to 15 ms total downstream missing tone.

The receiver gate remains blocked. Keep stale rejection intact and use matched sample-clock windows with independent tone, audibility and real-device checks to investigate genuine discontinuity. Do not replace the existing screen or promote based on this calibration.

Reproduce:

```sh
node backend/tests/e2e/calibrate-native-receiver-callback.mjs calibration.json
node backend/tests/e2e/analyze-native-receiver-continuity.mjs native-receiver-paired.json fb312ba6ce1fb7f443a01b244480684b7f9c510d replay.json
```
