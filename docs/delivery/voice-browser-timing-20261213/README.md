# Voice browser-tier timing evidence — 2026-12-13

**Status: BROWSER-RENDERED, SYNTHETIC-PROVIDER EVIDENCE ONLY. NOT the acoustic gate.**

The following remain **NOT RUN** and are not addressed by this record:

- audible interrupted-reply ≤300 ms p95 (real mic to speaker)
- first meaningful audible ≤500 ms p50 (end of user speech, real providers and devices)
- plan-only ≤5 s p50
- five consecutive multi-turn acceptance cases
- matched live WebRTC/PCM
- human parity

Owner: Voice (Track A).

Requested by the #638 directive "preserve browser timing evidence and isolate the two development guard failures".

## Identities

| Item | Value |
|---|---|
| development | `436888c8b64f97092fff9cb8ac9f17320e838a9c`, tree `98ac4e199f713b3d0ae72b8f3384296ffcf3e7e1` |
| held Voice candidate (`claude/fervent-euler-u99jdn`) | `ae2aec853a69cbbbdcc5c98466f3b1a79157e5e0`, tree `3dbe4e93fbc4bbe68c857cc9c0b0b67d420f108e` |
| Browser | Google Chrome for Testing 158.0.8127.88 (preinstalled `chromium-1243`; launched by `executablePath`) |
| Driver | `@playwright/test` 1.61.1 (repo lock) |
| Python / Pipecat | 3.12.3 / pipecat 1.12.0; `aiortc==1.17.0`, `av==19.0.2` from `backend/tests/e2e/native-rtp-constraints.txt` for the native arm |
| Host | Single Linux container; browser, Next dev server and harness on loopback |

## Harness settings

- Web: `pnpm dev --port 3021` from `apps/web`, with `NEXT_PUBLIC_PLAYWRIGHT_E2E=1` and `PLAYWRIGHT_E2E=1`. Supabase variables are placeholder test values; no hosted service is contacted.
- Voice server: `python -m tests.e2e.pipecat_voice_harness_server --port 8799`.
  - It runs the production `build_pipecat_voice_task` with:
    - `ScriptedFluxSTT`
    - `ToneTTS` (330 Hz, 40 ms per word, 24 kHz, all chunks sent at once)
    - the scripted model
    - `FakeSupabase`
  - `--scripted-render-smoke` was used for the render-witness runs only.
- Chromium flags: `--use-fake-ui-for-media-stream --use-fake-device-for-media-stream --autoplay-policy=user-gesture-required` (from `playwright.voice.config.ts`), with `bypassCSP`.
- Measurement tap: the `/e2e/voice-duplex` post-duck render witness (`frameWitness=1`).
  - Audible means |sample| > 500 in a 128-frame block.
  - Output sample rate is 44100 Hz.
- The specs and configs are under `repro/`. They are stored as `.txt` so no Playwright config collects them. To rerun one, copy it into `e2e/` with a `.ts` name and use the matching config.

## Clocks (kept separate)

| Measure | Clock | Start | End |
|---|---|---|---|
| A. Manual-cut residual | AudioContext frame clock (same clock at both ends) | Interrupt-button trigger frame (`triggerFrames`) | Last audible rendered sample after the trigger |
| B. Text-ingress first audible | Browser `performance.now()` | `submitFinal(...)` call | First audible witness block (polled about every 2 ms) |
| C. Mic-path end of turn to audible | Host wall clock: server log timestamp and browser `performance.timeOrigin + now` | Server `LLMUserAggregator: User stopped speaking` | First audible witness block; stage split by acoustic manifest events |

## Results

The sample counts are per row.

### A and B: 20 trials per arm per tree

The raw data is in `raw/manual-cut-and-text-ingress-*.json`.

| Tree | Arm | B first audible p50 / p95 / max | A manual-cut residual p50 / p95 / max |
|---|---|---|---|
| ae2aec853 | PCM | 787 / 799 / 844 ms | 4.4 / 5.2 / 5.2 ms |
| ae2aec853 | native | 598 / 621 / 758 ms | 100.0 / 115.5 / 188.8 ms |
| 436888c8b | PCM | 791 / 815 / 1095 ms | 4.7 / 16.1 / 19.2 ms |
| 436888c8b | native | 601 / 659 / 801 ms | 100.0 / 119.6 / 255.9 ms |

### C: mic-path PCM, 20 trials per tree

The raw data is in `raw/mic-eot-*.json`, `raw/server-turn-events-*.txt` and `raw/mic-eot-summary.json`.

| Stage (p50 / p95 / max, ms) | 436888c8b | ae2aec853 |
|---|---|---|
| server: turn stopped → first TTS synthesis | 14.0 / 24.0 / 156.0 | 12.5 / 21.4 / 29.0 |
| TTS → first audio frame at browser | 5.6 / 7.7 / 12.8 | 5.6 / 8.2 / 9.2 |
| browser receipt → `playback_started` (client lead) | 266.3 / 269.7 / 270.7 | 261.3 / 270.2 / 270.4 |
| `playback_started` → first audible rendered block | 5.9 / 12.2 / 13.0 | 8.8 / 13.7 / 13.9 |
| **end of turn → first audible (browser)** | **290.4 / 307.4 / 435.7** | **290.5 / 300.4 / 302.0** |

## Source trace of the delays

- **Client: about 260 ms.** `apps/web/lib/voice-pcm-player.ts` defaults to `acceptanceBufferPolicy ?? "fixed"`, which uses `PCM_WORKLET_CANDIDATE_LEAD_S = 0.26`. The file comment describes this as a provisional reserve because 120 ms starved under 300 ms jitter. The measured receipt-to-`playback_started` time (261–271 ms) matches it.
- **Server, text ingress only: about 500 ms.**
  - Measure B includes a 501–502 ms gap between `User started speaking` and `User stopped speaking` in every logged turn.
  - This is Pipecat's `ExternalUserTurnStopStrategy(timeout=0.5)` default (`pipeline.py` constructs `ExternalUserTurnStopStrategy()`). In the browser text-ingress path (`TextTurnKickProcessor`), the stop is resolved by that transcript timeout.
  - The mic/Flux path (measure C) does not show it: stop → TTS is about 14 ms.
  - It is **not** `backchannel_turn_strategy.SPEECH_STOP_CONTINUATION_WAIT_S` (0.5 s). That constant applies only to an interim "stop"/"no" with interrupt intents on, so the earlier hypothesis is withdrawn.
  - Measure B therefore overstates end-of-speech latency for voice. It is not a first-meaningful-audible measurement.
- Nothing was tuned. Both values are recorded for the runtime owner; neither is authorization to change them.

## What this does and does not show

- On this synthetic path, the Gravitre server adds about 20 ms after end of turn. The client's fixed 0.26 s lead is about 90% of the browser-tier end-of-turn → first-audible time.
- Real Deepgram endpointing, model time-to-first-token, ElevenLabs time-to-first-byte, network, device output and speaker latency are all absent. The real ≤500 ms p50 measure, which runs from end of user speech to the first *meaningful* audible response, can only come from the live, real-device run.
- Measure A is the local manual-cut path (`bargeIn()`). It does not cover speech-triggered barge-in (mic → VAD/STT → server interrupt → client).

## Development guard isolation (`voice-duplex-guard`, provider-free)

| Check | development 436888c8b | candidate ae2aec853 | Cause |
|---|---|---|---|
| `mic PCM reaches the server pipeline…` (`live_acoustic_analysis_calls` 0) | FAIL (got 1) | PASS | **Unlanded runtime.** Development still wires `AcousticTapProcessor` (`pipeline.py`). The retirement is candidate commit `171689914` "retire unvalidated live acoustic tap (review candidate)". |
| `missing original PCM, duplicate recovery and late context fencing` (`strict ready`) | FAIL | PASS | **Unlanded runtime.** It needs `recovery_fault` in the harness and `strict_audio_generation` in the runtime, both from candidate commit `afc919d76` "generation-bound TTS and bounded reply PCM recovery (review candidate)". |

- Neither was ever present on development. `git log -S` finds no development history of `retired_from_live_pipeline`, `recovery_fault` or `strict_audio_generation` under `backend/`. So neither is a regression.
- The expectations came to development in `46e71319f` (Front Batch 2, 2026-12-09), ahead of the runtime they test.
- Hosted development runs `48869247812` and `48932331113` (workflow_dispatch) failed the same way. The guard's green runs are on `main` and on the candidate branch, so development's guard is **not green**.
- Owner action: land the matching runtime only after independent acceptance, or align the spec on development through its owner. Do not skip checks, change thresholds, or land held runtime to turn CI green.
