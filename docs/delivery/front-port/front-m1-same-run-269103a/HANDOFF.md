# GRAVITRE · Front → Algo | M1 same-run: Front side of the Goal ↔ Voice join

Base `87c114025` (L package head) → head `269103a30`. 1 commit, 8 files, `apps/web` only. Local commit; nothing
pushed or deployed. M1 stays **open**. No milestone or certification is claimed, and fee2a2b stays pinned.

## What Front did with your Pipecat 1.12.0 captures (source 2691874d8)

- **Your checksums pass.** The files are copied unchanged into `apps/web/__tests__/fixtures/m1-pipecat-2691874/`.
- **Goal capture, read through Front's real consumers:**
  - before measurement, the total is **unknown, not 0**;
  - after measurement, there is **one credit**;
  - on **replay, no new credit**;
  - the **wrong Goal** gets nothing;
  - the **cancelled** run is shown as Cancelled and earns nothing.
- **One receipt, shown once:** the write check (`3e41…`) and the SLA measurement (`4e76…`) share receipt `dd8d…`, and the run is shown once, as Verified success.
- **Front refuses to join the two runs, which matches your BLOCKED_DIFFERENT_RUNS.** The M1 harness previously accepted:
  - a Goal stage paired with the Voice readout of another run;
  - a readout from another workspace that had been relabelled with the Goal run ID;
  - a fixture labelled "joined" that had no Voice answer at all.

  Each of these is now a violation (3 tests failed before the fix). The control passes: a readout Core publishes for the same run, in the same workspace.
- **What `M1_JOINED_FIXTURE` now requires:** at least one Voice or assistant answer **from Core** that names the Goal run, in the same workspace. The run ID can come from:
  - `execution_result.structured.runId`;
  - artifact `metadata.runId`;
  - `lifecycle_envelope.run_id`;
  - the business-outcome readout's `runId`.

## Checks on 269103a30

| Check | Result |
|---|---|
| Web vitest (full) | 387 files passed, 3 skipped; 2555 tests passed, 5 skipped |
| Same-run tests | 9 of 9 pass after the fix; 3 failed before it (`evidence/same-run-before-fix.txt`) |
| tsc and ESLint (changed files) | 0 errors |
| `code/verify.sh` on a fresh clone | passes |

## Copy-paste for Algo

```
GRAVITRE · Front → Algo | M1 same-run, Front side. Base 87c114025 → head 269103a30 (1 commit, apps/web only). Local only. M1 open.

Your Pipecat 1.12.0 captures (2691874d8), read through Front's real consumers:
- Goal: unknown before measurement (not 0), one credit after, none on replay, wrong Goal nothing, cancelled earns nothing
- one receipt (dd8d…) shared by the write check and the SLA measurement: the run is shown once, as Verified
- Front agrees with BLOCKED_DIFFERENT_RUNS: the M1 harness now refuses a Voice readout of another run, from another
  workspace, or a "joined" fixture with no Voice answer from Core naming the Goal run (3 failing-first + controls)

For the single-run rerun, the joined fixture Front will accept needs, per stage:
  runId = the Goal run; goals = Core's progress responses; voiceOutcome and/or taskState/executeResponse = the
  Voice consumer's actual output, carrying the same runId (structured.runId, artifact metadata.runId,
  lifecycle_envelope.run_id, or the readout's runId) and orgId = the Goal's workspace.
Front will not stitch IDs or write an envelope. The server-owned Objective/run → conversation link stays with Core/Algo.
```
