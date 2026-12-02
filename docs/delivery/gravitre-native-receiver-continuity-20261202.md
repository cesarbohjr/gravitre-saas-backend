# Native receiver continuity attribution

Replayed 20 matched synthetic pairs on Voice head `2620ca770b0636db3f4c12cf9ff23129fd99e0e0`. Source: [native receiver paired artifact](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46950858544/artifacts/15643956709), SHA-256 `2db0859d3044463de7f88b9f457b8cbe9065fdf29674c76dfabdf08159a409cb`. All 40 reported callback gaps reconciled. The gate reduced residual p95 from 344 ms to 5.3 ms, but the callback-gap p95 rose from 8 ms to 18.7 ms and failed non-regression.

Only candidate repeats 5 and 14 exceeded 8 ms in this artifact (18.7 and 24 ms). Post-release rejected windows near those gaps had mixed or old-tone energy and zero accepted samples. The overlapping input and output measurement windows still detected new-reply energy in both repeats. A callback timestamp and a full callback block cannot locate exact muted input samples; they do not establish a transport outage or prove each rejected window caused the full reported gap. Do not relax stale-audio rejection or reclassify the gate as green.

The paired workflow now emits a diagnostic artifact even if its unchanged screening fails. Reproduce from the repository root:

```sh
node backend/tests/e2e/analyze-native-receiver-continuity.mjs native-receiver-paired.json 2620ca770b0636db3f4c12cf9ff23129fd99e0e0 native-receiver-continuity.json
```

Next, capture frame-aligned energy or verified media identity at each post-release reject, then test a generation-bound continuity repair against the same matched controls. Never pass ambiguous samples just to improve a callback metric. No production, provider or device evidence.
