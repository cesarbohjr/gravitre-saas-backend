# Native Voice interruption screening

The gate retains the existing native reference bounds: at most 300 ms of residual old audio, at most 100 ms of in-reply second-tone gap, and at least 1500 ms of second-tone span. Missing, non-finite, string and negative measurements now fail explicitly instead of relying on JavaScript coercion. Stage timings are diagnostic and cannot replace measured browser audio.

| Synthetic artifact | Trials above 300 ms | Browser residual p50 / p95 | Browser input to server marker p95 (estimate) | Server marker to cancellation p95 | Cancellation to native clear p95 |
| --- | --- | --- | --- | --- | --- |
| [Voice head `2620ca7`](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858382) | 20 / 20 | 357 / 376 ms | 157 ms | 0.11 ms | 1.02 ms |
| [Earlier `4840a1a`](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46934932997) | 20 / 20 | 355 / 376 ms | 162 ms | 0.05 ms | 0.59 ms |

Both ZIPs matched their published GitHub SHA-256 digest, and replay through the revised evaluator produced exactly their original failure lists. Browser-to-server estimates use measured monotonic clock offset; their p95 clock uncertainty was 1.05 and 0.60 ms respectively. Individual stage percentiles are not additive, and the browser measurement is not physical speaker output.

The server acted promptly after the interruption marker in this fixture. The next diagnostic should pair ingress detection with receiver/audio-worklet observations and match cancellation to the last old-epoch packet and sample. Do not tune server cancellation, lower the bound, or promote from this reference. No device, provider or live evidence is claimed.
