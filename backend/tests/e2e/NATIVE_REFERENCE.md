# Native Voice synthetic reference (not an acceptance result)

With the isolated reference dependencies installed, run from `backend`:

```sh
python -m tests.e2e.run_native_reference_server_checks
node --test tests/e2e/test_native_reference_screening.mjs tests/e2e/test_reference_generation_gate.mjs
```

The server lane requires Pipecat 1.12.0 with the WebRTC extra, aiortc 1.17.0, and
PyAV 19.0.2. It rejects missing or mismatched versions, outbound connections,
and any skipped check. The two WebRTC-dependent check files are intentionally
outside default pytest discovery. The pure marker unit checks remain in it.

For the separate native browser reference, install the frozen JavaScript lock
with `npm ci` in `backend/tests/e2e` and qualify the exact full Chromium binary
with `node native_reference_runner_pin.mjs`. Bundle `reference-client.mjs`
with the locked esbuild:

```sh
./node_modules/.bin/esbuild reference-client.mjs --bundle --format=esm --platform=browser --outfile=reference-client.bundle.js
```

Use an isolated runner capable of loopback ICE. From `backend`, serve the
fixture only on loopback via
`python -m uvicorn tests.e2e.native_reference_harness:app --host 127.0.0.1 --port 8797`.
Then run `node run_native_reference_browser.mjs` from `backend/tests/e2e`.
Neither synthetic server-hop nor browser screening is physical or provider
acceptance, and neither can promote a transport.
