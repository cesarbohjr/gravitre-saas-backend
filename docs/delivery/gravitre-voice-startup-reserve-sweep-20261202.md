# Voice startup reserve sweep — 2026-12-02 UTC

Experiment only. Keep the current playback policy and existing promotion gates.
Replayed 144 adaptive reply traces (72 scenarios, two replies each) from
[hosted QA06 evidence](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46968587486/artifacts/15655070326).
The accepted evidence SHA is `e7fb48a28f1f22c689c6b08707ee821bb2667fae`.

```sh
node --test apps/web/scripts/voice-playback-continuity/*.test.mjs
node apps/web/scripts/voice-playback-continuity/replay-startup.mjs \
  buffer-comparison.json e7fb48a28f1f22c689c6b08707ee821bb2667fae > startup-sweep.json
```

Reconstruct PCM lengths from recorded packet sizes with odd-byte carry and pass
constant-valued PCM through the real resampler and queue. Preserve accelerated
startup, recovery behavior, deficit margin and the 480 ms timeout. Only change
the guarded reserve floor. Report seeds 1/2 separately from seed 3; all seeds
are from the same historical capture, not independent prospective validation.
Repeat with a constant one-render-quantum offset as a sensitivity check.

| Reserve floor | Replayed 1× uniform p95 (no added offset) | Replies with any gap | Replies with over 20 ms total gap |
| ---: | ---: | ---: | ---: |
| 340 ms | 480.1 ms | 0 | 0 |
| 320 ms | 480.1 ms | 2 | 0 |
| 300 ms | 480.1 ms | 16 | 1 |
| 280 ms | 480.1 ms | 22 | 11 |
| 260 ms | 480.1 ms | 24 | 22 |
| 240 ms | 480.1 ms | 24 | 24 |

Gap counts use all 144 traces; p95 was the same in the two seed groups (16
and 8 observations). Adding one render quantum moved the 1× uniform p95 to
483.0 ms without changing the gap counts. Eight of the 24 1× uniform replies
started below the reserve target at the modeled timeout at every floor. This
rules out lowering the fixed floor alone as the next candidate on this trace set.
The real hosted 1× uniform adaptive p95 was 460.0 ms; baseline replay absolute
error at p95 was 21.2 ms and 31.8 ms in the two seed groups. Do not claim browser
parity or acoustic acceptance from this model.

**Next experiment:** capture worklet-clock packet admission and the startup
decision (reserve ready versus timeout) alongside main-thread arrivals, then
test the deficit estimate and timeout independently against the unchanged
browser promotion matrix. No runtime change, candidate promotion, provider or
device acceptance. M1 remains open.
