# Voice codec preflight: independently inspected failure

Source under test: `a4f2566854d6a042009e633cf7cbef92b4d9930b` (PR #610).

- Hosted run: https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46340259835
- Preflight job: https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/46340259835/job/141589985967
- Artifact: `reference-codec-preflight-a4f2566854d6a042009e633cf7cbef92b4d9930b`, ID `15341591858`.
- Downloaded archive SHA256: `c074f105c3b23677f0e074d052c0bc053b28221b2eaf4efd3ecf0a90edffd93e`, matching the digest displayed by GitHub.

Independent JSON inspection verified exact source SHA, 24 unique trial keys and all combinations of four modes, three repetitions and two fence states.

| Mode | Completed / attempted | Replacement packets scheduled per trial | Failure |
| --- | --- | --- | --- |
| pcm-ordered | 6 / 6 | 100 | None |
| pcm-deadline | 6 / 6 | 100 | None |
| opus-ordered | 0 / 6 | 0 | duplicate or misaligned codec timestamp |
| opus-deadline | 0 / 6 | 0 | duplicate or misaligned codec timestamp |

The PCM trials include finite measured replacement audio onset. This is synthetic browser evidence, not human listening acceptance. The `generationAccounting.rendered` field counts scheduled packets; AudioWorklet measurements independently observe signal energy, not individual packet identities.

The first failed trial records generation-one timestamps 0 through 240000 microseconds in 20000-microsecond steps. The callback that fails ledger validation was previously omitted because the trace append occurred after validation. These records cannot establish the rejected timestamp, its exact cause, or a correct padding policy. Do not relax the ledger or treat Opus as passing from this evidence.

## Prepared diagnostic change

`run_reference_codec_matrix.mjs` now records each raw encoder callback before ledger validation: timestamp, duration, byte count, generation, submitted/consumed counts and whether final flush has begun. A rejection preserves its error on that record. Successful records still receive validated sequence and encode timing. No payload bytes, credentials or transcripts are logged. The existing error path and network dependency remain unchanged.

Local validation: `node --check backend/tests/e2e/run_reference_codec_matrix.mjs` succeeds. The existing five-file codec/identity/network/diagnostics/lifecycle contract selection passes **35 tests, zero skips**. Local browser reproduction could not run: the installed Chromium launcher has no executable, and the Playwright browser download returns HTTP 403. No browser pass is claimed.

Publication was blocked by automatic approval review pending explicit user permission to push to the existing Voice PR branch. Hosted verification of the diagnostic change is NOT RUN. After publication, retrieve the new exact-head preflight artifact, inspect rejected callbacks, repair only the evidenced cause and reverify all 24 trials before accepting network results.

Voice parity remains NOT CERTIFIED. No production change, merge, model switch or transport promotion was performed.
