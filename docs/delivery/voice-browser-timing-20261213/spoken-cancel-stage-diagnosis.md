# Spoken cancellation: first slow stage (Voice, Track A, V1 trace)

Scope: coordinator directive 7663466835. This note isolates where time goes in spoken cancellation. It does not change runtime code or thresholds, and it adds no paid rerun.

## Identity

- Runtime tree under test: development `436888c8b64f97092fff9cb8ac9f17320e838a9c`, tree `98ac4e199f713b3d0ae72b8f3384296ffcf3e7e1`.
- Retained timing: paid run 49045129738 on the same commit (repeated paired, three repetitions). Only aggregates and stage offsets are copied here. No audio, transcripts or logs are copied.
- Provider-free probe: `repro/test_zz_cancel_stage_probe.py.txt`. It drives the production `BackchannelAwareUserTurnStartStrategy` with pipeline defaults (grace 0.6 s, wordless wait 1.8 s) and the bot speaking, 10 runs per cell. Raw output: `raw/spoken-cancel-decision-probe-436888c8b.jsonl`.

## 1. Retained live timeline (ms after cancel input start; 500 ms limit)

| Rep | Engine | Result | First STT signal | Classified (stop_command, not by timeout) | InterruptionFrame | BotStopped |
|---|---|---|---|---|---|---|
| 1 | pipecat | PASS | 472.0 | 473.1 | 473.2 | 478.3 |
| 1 | livekit | FAIL | 713.5 | 715.1 | 715.2 | 722.7 |
| 2 | pipecat | PASS | 486.4 | 487.6 | 487.7 | 493.2 |
| 2 | livekit | FAIL | 752.3 | 760.4 | 761.6 | 769.3 |
| 3 | pipecat | FAIL | 695.0 | 699.9 | 700.6 | 706.6 |
| 3 | livekit | FAIL | 513.8 | 515.1 | 515.1 | 523.4 |

- "First STT signal" is `ProposedUserStartedSpeakingFrame`, which arrives together with a six-character interim.
- From the first STT signal to BotStopped takes 6–17 ms in every trial. Classification takes 1.1–8.0 ms after the interim. InterruptionFrame follows classification within 1.2 ms.
- `resolved_by_timeout` is false in all six trials. The continuation wait (`SPEECH_STOP_CONTINUATION_WAIT_S`) and the grace timer did not run.
- The cancel recording (identical in every repetition, 16 kHz, 1904 ms) has its first voiced word at about 30–510 ms. The first STT signal therefore lands between about 40 ms before and 240 ms after the first word ends.

**First slow stage: upstream speech recognition of the first spoken word.** About 480 ms of the 500 ms budget is the user still saying the word. Recognition latency on top of that (−40 to +240 ms) decides pass or fail. Gravitre's own decision and cut take at most 17 ms.

## 2. Provider-free decision time (ms from speech start to interrupt decision, p50 of 10)

| Input while bot speaks | Intents off | Intents on |
|---|---|---|
| Unambiguous cancel word, one interim | 0.05 | 0.05 |
| Bare "stop" with no next word | 0.05 | 601 |
| Spoken continuation: "stop", then "stop talking" at 120 ms | 120.4 (decided on arrival of "stop talking") | 120.4 (decided on arrival of "stop talking") |
| Wordless speech start, no transcript | 1806 | 1806 |

- An unambiguous cancel word, like the one in the paid fixture, is decided as soon as the interim arrives. This matches the live 1–8 ms.
- With intents on, a bare "stop" waits for a possible continuation. It is decided at 601 ms. The reason: the grace timer (0.6 s) runs before `_bare_stop_settled` is checked, so the effective wait is max(grace, 0.5 s after the interim). This path did not run in the paid trials. It is recorded as an observation for the owner and Core, not as a fix: the directive forbids tuning the continuation wait or weakening false-cut protection on a hypothesis.
- A spoken continuation is decided when its next words arrive. The 0.5 s wait does not delay it.
- Wordless speech at strategy level is held for the 1.8 s wordless window (false-cut protection). The fast "wordless control" in the paid battery (`interrupt`, InterruptionFrame 4–9 ms after input start) is a client control message, not this audio path. It shows the cut path itself is fast, but it is not comparable at the STT stage.

## 3. Gate-definition observation (for the owner and coordinator; no change made)

The spoken-cancel limit is 500 ms measured from cancel input start. A one-word cancel lasts about 480 ms, so the limit leaves about 20 ms for recognition plus cut. Measured from the end of the first word, the same six trials give a cut of about 0–260 ms. Whether the gate should be referenced to input start, word end, or a different fixture is a gate-definition decision. This note does not change it.

## Not tested

- Real Flux recognition latency per word length and per transport. Only three samples per engine exist, from one fixture.
- Why livekit's first STT signal is later in two of three repetitions (transport framing versus recognition). This needs per-packet ingress timestamps, which the retained artifacts do not contain.
- Physical playback stop on a real device (V4/V7). NOT RUN.
- False-cut controls (backchannel or noise during a reply) under live STT, alongside any future change.
- Certification: these are diagnostic results, not a gate pass.
