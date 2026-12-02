# Voice paired startup readback — 2026-12-02 UTC

Evidence hardening only. Parent preview: `fd035f953f4609b08f0c84d2b770dd73c47e8ec1`.
Replayed [hosted QA06 artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46968587486/artifacts/15655070326)
from `e7fb48a28f1f22c689c6b08707ee821bb2667fae`: 216 scenarios in three reconstructed
shards. The original measurements and rejection verdict were unchanged. The new report
pairs observations by seed, rate, split, jitter profile, delivery pace and reply number.

| Delivery | Jitter | Fixed p95 | Adaptive p95 | Median paired change |
| --- | --- | ---: | ---: | ---: |
| 1× | Clean | 260 ms | 299 ms | +46 ms |
| 1× | Uniform | 380 ms | 460 ms | +70 ms |
| 1× | Burst | 261 ms | 318 ms | +42 ms |
| 2× | Clean | 240 ms | 100 ms | −140 ms |
| 2× | Uniform | 358 ms | 360 ms | 0 ms |
| 2× | Burst | 240 ms | 100 ms | −140 ms |

Each row uses 24 paired starts. The fixed comparator had 12 acoustic failures and about
5.8 s of accumulated in-reply gap; adaptive had zero in this artifact. This is not
evidence to select fixed or promote adaptive. Investigate 1× uniform jitter first; preserve
zero audible discontinuities and the existing startup and interruption gates.
The validated source identity and canonical fixture are now enforced at aggregation
and promotion. Three new gate regression tests, seven total Voice diagnostic tests,
18 workflow compiler tests and 11 router tests passed locally. No new browser/device
or provider acceptance asserted. No runtime policy changes. M1 remains open.
