# Native receiver render attribution (2026-12-03)

This synthetic-only diagnostic compares a browser AudioWorklet's same-clock
tone bins with the receiver classifier's recorded rendered mute spans. For each
bin that qualified at the delayed upstream tap but not at output, it intersects
the bin's half-open frame range with the rejected halves of completed classifier
windows. An admitted half contributes nothing. Uncovered bins explicitly have
no recorded overlap; this is not evidence that they played continuously. Quiet
and clean classifier paths do not emit audit rows. Tone qualification and
mute-span overlap do not measure physical speaker output.

## Exact-head replay

Input: hosted run 46998947116, artifact 15669835180, source
`7091ecef95018468dce681155c74c9112c119ff6`, ZIP SHA-256
`1656e153b14908d87753f7e925f92be77dea090e596bd175e101a3058571eba3`.
Replay the production-independent CLI:

```sh
node backend/tests/e2e/analyze-native-receiver-continuity.mjs \
  native-receiver-paired.json 7091ecef95018468dce681155c74c9112c119ff6 attributed.json
```

20 matched pairs, zero bypass downstream-only missed-tone bins. Across the
20 gated trials, there were 44 downstream-only missed-tone bins: 13 fully
overlapped recorded rejection, 31 partially overlapped, none were uncovered.
Of 9,232 overlapped frames, 8,800 were in classifier windows marked mixed and
432 in windows marked ambiguous. Every affected bin overlapped a mixed window.
These are exact frame intersections, not proof of the generation identity of
the mixed audio, of an audible drop of the whole bin, or of any safe fallback.
They argue against relaxing mixed-window checks based on callback quantization.

The parent evidence's callback gap p95 was 24 ms gated / 5.33 ms bypass;
interruption residual p95 was 8 ms gated / 298.67 ms bypass. The legacy
non-regression flag and promotion eligibility are still false. The control had
two trial-level issues (residual and screening on repeat 11, screening on
repeat 17). The tightest useful next experiment is a transport-independent
identity control across codec mixing/concealment, not changing classifier
thresholds to accept already observed mixed windows. This diagnostic does
not change audio behavior, thresholds, routing or production.
