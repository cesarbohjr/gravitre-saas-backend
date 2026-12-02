# Voice worklet startup diagnostics (synthetic only)

This experiment follows the [reserve sweep](gravitre-voice-startup-reserve-sweep-20261202.md). It isolates message delivery from the actual startup decision, without changing the default buffering policy, output, or promotion thresholds.

Run from `apps/web` after installing its locked dependencies and Playwright Chromium:

```sh
VOICE_DUPLEX_SOURCE_SHA="$(git rev-parse HEAD)" \
  node scripts/voice-playback-continuity/run.mjs --startup-trace --out /tmp/voice-startup-trace.json
```

The separate diagnostic runs fixed/adaptive at 1x/2x and clean, uniform and burst jitter (48 kHz, odd-byte split, seed 1). Unlike the full paired comparison, this is a small hypothesis check, not evidence for promotion. The runner rejects combining this switch with either certification mode.

For each of the two synthetic replies, the trace joins:
1. First main-thread arrival and actual main-thread PCM post.
2. Accepted, nonempty worklet admissions (sequence, posted/admitted audio-clock frames and playable frame count).
3. The exact render frame where the queue began playing, its reserve and target, and whether it started because the reserve/minimum wait was satisfied or because the timeout forced a start. If both conditions are true, the start is classified as reserve-ready.

The evidence contains no audio samples, transcript, identifiers from real sessions, or provider data. It is disabled in the application. At most 64 admissions are captured per epoch and only one batch is emitted on initial startup; a capped or irreconcilable trace fails the diagnostic. Barge-in separates epochs. The same-origin AudioContext clock resolution is roughly one render quantum for postings/admissions; dispatch deltas are not network delay, physical output onset, or wall-clock measurements. The existing recorded-signal measurements remain independent.

A deterministic worklet test checks that opt-in leaves output samples and existing player messages identical, attributes timeout and reserve-ready starts at exact sample frames, and keeps late packets out of the new epoch.
