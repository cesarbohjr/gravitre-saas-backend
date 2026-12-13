# Paid live-provider run 49045129738: voice arm diagnosis

**Status: FAIL. Server-received PCM evidence only. Physical playback, devices and human review are NOT RUN.**

- Source: development `436888c8b64f97092fff9cb8ac9f17320e838a9c`.
- Workflow: `voice-gates-2-3.yml`, `workflow_dispatch` with `run_paid_voice_acceptance=true`. It was explicitly approved by the user in the Voice owner session on 2026-12-13.
- Providers, as configured by the runner: Deepgram Flux STT, ElevenLabs `eleven_flash_v2_5`, Anthropic inference, pipecat-ai 1.12.0, LiveKit server 1.13.11 (loopback only).
- Inputs: the pinned synthetic recordings named in the runner manifest.
- Raw artifacts stay in the Actions run and are not copied here. This summary has aggregates and failure categories only.

## Verdicts (no retries)

| Repetition | Voice (10 trials) | Native assignment (4 trials) |
|---|---|---|
| 1 | FAIL (1 of 10: livekit `spoken_cancel`) | PASS |
| 2 | FAIL (3 of 10: livekit `spoken_cancel`, pipecat `reconnect`, livekit `reconnect`) | PASS |
| 3 | FAIL (4 of 10: both `spoken_cancel`, both `reconnect`) | PASS |

In all 3 repetitions, `baseline`, `backchannel` and `interrupt` passed on both engines.

## Failure 1: `spoken_cancel` stops the original reply late (OriginalReplyCutoffExceeded / OriginalWorkCancellationDeadlineExceeded)

The limit is 500 ms from the start of the spoken cancel input, as the received original reply cutoff.

| Engine | Received cutoff (ms), reps 1–3 | Original-work cancel observed (ms) | Result |
|---|---|---|---|
| pipecat | 470, 415, 696 | 475, 490, 704 | 2 of 3 pass, both close to the limit |
| livekit | 774, 483, 566 | 718, 765, 519 | 0 of 3 pass (rep 2 failed the logical-cancel deadline only) |

For comparison, the `interrupt` scenario (wordless barge-in) is cancelled in 1–2 ms and cuts the reply at 0 ms (pipecat) or 44–66 ms (livekit). The extra delay is specific to the *spoken* cancel path.

**Hypothesis, not verified:** `backchannel_turn_strategy._bare_stop_settled` waits `SPEECH_STOP_CONTINUATION_WAIT_S = 0.5` s after an interim "stop"/"no" for a next word before deciding. That wait is in the observed range: the cancel is observed about 475–765 ms after the input starts. The runtime owner must confirm it with stage timing before any change. This record changes nothing.

## Failure 2: `reconnect` answers from history instead of restating content (GeneratedAnswerContentMismatch)

- After a fresh session joins the same conversation, which already holds 2 durable messages, the model answered in 4 of 6 trials that the rewrite was "already done / in my previous message". It did not deliver the requested content.
- It passed in repetition 1 on both engines, so this is non-deterministic model behaviour under the live provider.
- For a voice user who can't see the earlier text, that is a content and continuity failure. It falls under the Voice parity standard items for conversational grounding and no false completion.
- The owners are the response-composition and intelligence owners, together with Voice.

## Side measurements (server-received PCM, not audible)

These come from `baseline`, `backchannel` and `reconnect`, with n=9 per engine.

| Engine | Input end → server end of turn, p50 / p95 | End of turn → first received bot speech, p50 / p95 / min |
|---|---|---|
| pipecat | 783 / 1104 ms | 1914 / 2425 / 1733 ms |
| livekit | 662 / 670 ms | 1704 / 2950 / 1521 ms |

- Even before browser playout (about 260 ms lead), device output and speaker, the live response time from end of turn to first received speech is about **1.7–1.9 s p50**, against the **≤500 ms p50** first meaningful audible target.
- The 500 ms target is measured from end of user speech. The input-end mark used here is only an approximation of that.
- The first audio is usually a short acknowledgment such as "okay one moment", so first *meaningful* audio comes later still.
- This is a measurement, not a gate verdict. The gate stays NOT RUN until real devices and a speaker are measured.

## Noise, not causes

- `pipeline-failures.json` lists `model` and `settings` categories with no error type or HTTP status.
- These match Pipecat's `LLMSettings: the following fields are NOT_GIVEN` log line, which also appears in passing provider-free runs.
- The first `curl … :7880` failure is only the LiveKit readiness probe.
