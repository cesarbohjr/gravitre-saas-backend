# Voice Track A ledger: audit VS01–VS04 and VQ01 on exact development

Owner: Voice (Track A, PR #610). Core reviews Voice runtime. Nexus owns the M1 verdict. This ledger records evidence only. It makes no certification claim.

Boundaries kept: no live provider, paid run, deployment, managed setting, flag or default change, and nothing on `main` or production.

## Identity

| Role | Commit | Tree |
|---|---|---|
| Development (audit reference, unchanged since the audit) | `44cff61936cf03467d082cb83bdb39c81eeb3acc` | `fb6a5c88be5473293c46ff6714292612bf54d21b` |
| Voice candidate (branch `claude/voice-track-a`) | `5193a2946` | see commit |

Candidate commits, all on top of development:
1. `52fc75b68`: VS03, unbound audio labelled unverified.
2. `40c6bff13`: VS01/VS02, explicit acceptance profile, assessed from `session.ready`.
3. `5193a2946`: V2 duplicate-final control (test only).

## Findings and disposition

| ID | Disposition | Evidence |
|---|---|---|
| VS01 route profile | **Fixed (evidence path).** `voice_qualification_profile.ACCEPTANCE_PROFILE` names the baseline: Pipecat websocket PCM, Deepgram Flux `flux-general-en`, ElevenLabs `eleven_flash_v2_5`, 24 kHz. `assess_session_profile()` reads the session's own `session.ready` metadata; a missing or different value, or an STT fallback, is a mismatch. The paired harness records `served_profile` on every trial (record only). | `test_voice_qualification_profile.py` (7). Source defaults pinned: route opt-in, Flux, Flash v2.5. Hosted values are still unknown until a session reports them. |
| VS02 audible history | **Fixed (evidence path).** With `playback_grounded_history_v1` off, `audible_history` is `unconfirmed`, never a pass. No default change. | Same test file. |
| VS03 unbound reply evidence | **Fixed.** Unstamped audio is still credited for compatibility, but `ReplyPlayback.audio_binding` reports `unverified`, and the disconnect and interruption heard metadata carry it. Heard-text decisions are unchanged. The live path through `ReplyAudioStampProcessor` stays `verified`. | `test_voice_reply_binding_evidence.py` (7). These fail on development: negative control 7/7. |
| VS04 #610 modules | **Traced; no port.** Duplicate finals are already fenced at the source on development (`flux_stt.py` turn-index fence). It is now pinned by a V2 control that fails with the fence disabled. The committed-turn barrier and final-turn stability would each add a second turn state machine next to `ExternalUserTurnStopStrategy`, the backchannel strategy and the confirmation hold, so they are not ported. Possible narrow follow-ups, not started: (a) skip TTS synthesis for suppressed or disconnected replies; (b) passive false-final counters. | Trace summary below. |
| VQ01 exact-build qualification | **Open; local exact-tree evidence recorded.** Development head has 0 Actions runs; checks show only the Vercel preview comment and a skipped Supabase preview. | Local runs below. Trigger audit below. |

### VS04 trace (development vs #610 `a2fd2540`)

- **Committed-turn barrier** (`committed_turn_barrier.py`): PARTIAL on development.
  - Eager frames cannot commit a turn: they are `TextFrame`, swallowed by the aggregator.
  - The stop waits for a final: `wait_for_transcript=True`.
  - Filler deadlock is handled by the backchannel strategy.
  - Provider replays are dropped in `InterimAwareFluxSTTService._handle_turn_info`.
  - Not on development: duplicate-stop suppression and speculative adoption by provider-turn identity (adoption is by text). No observed failure.
- **Final-turn stability** (`final_turn_stability.py`, flag default off on #610): mostly covered by development's confirmation hold (`_hold_bare_confirmation`). There is no general 400 ms grace for non-confirmation finals. Porting would stack two holds on "yes".
- **TTS generation binding** (`tts_generation_binding.py`): PARTIAL. Development binds after TTS (`ReplyAudioStampProcessor`, `bind_audio_context`) and drops audio of cancelled or muted replies. Not on development: skipping synthesis before the provider call, conflict detection, and no eviction.
- **Turn-audio evidence** (`turn_audio_evidence.py`): PARTIAL. The latency observer and turn trace stamp eager, final, stop and first-audio events. Not on development: false-final, duplicate and audio-without-stop counters.

## Exact-tree provider-free evidence (local)

Runner: Linux container; Chromium for Testing 158.0.8127.88 via Playwright 1.61.1. Harness: `pipecat_voice_harness_server.py` (scripted Flux STT, tone TTS, scripted model, fake Supabase). Values: `https://test.supabase.co`, `anon-test`. No provider is reachable.

| Check | Development `44cff619` | Candidate `40c6bff1` |
|---|---|---|
| `tests/services/pipecat_voice` | 1677 passed, 1 skipped | 1691 passed, 1 skipped (+14 new) |
| Browser duplex guard + render smoke (`VOICE_SCRIPTED_RENDER_SMOKE=1` on candidate) | 3 passed, 2 failed | 6 passed, 2 failed, 3 skipped |

The two browser failures are the same on both trees, and are the first failing assertions on development:
1. `mic PCM reaches the server pipeline…`: `live_acoustic_analysis_calls` expected 0, got 1. This needs acoustic-tap retirement (held candidate `171689914`), which is not on development.
2. `canonical PCM recovery…`: `strict ready: ["session.ready","metrics"]`. This needs the recovery candidate `afc919d76` (held), which is not on development.

Neither is introduced or fixed by this candidate. Both stay visible.

## Workflow trigger isolation (VQ01)

| Workflow | Trigger | Provider/production reach | Finding |
|---|---|---|---|
| `voice-gates-2-3` | PR paths; dispatch | Paid jobs need `workflow_dispatch` and `run_paid_voice_acceptance == true`, environment `acceptance` | Isolated. |
| `voice-stt-control-latency` | PR paths; dispatch | Provider steps need `run_paid_provider_tests == true`. The job binds environment `acceptance` even on PR runs. | Paid steps are isolated. The environment binding on PR runs is worth narrowing (owner decision). |
| `voice-duplex-guard` | PR paths; nightly; dispatch | Passes the real `SUPABASE_URL` / anon key to a harness that runs on test values (shown locally, same result) | Low risk. Test values would do. |
| `voice-slo-gates` | **Nightly schedule** | Live Talk turns against `api.gravitre.app` with the production service-role key | Production probe. It does not qualify development. Reported, not changed (production). |
| `release1-chat-voice-revocation-e2e` | push to `main` | environment `production` | Production. Out of Voice development scope. |
| `voice-browser-render`, `voice-livekit-candidate`, `issue-535-voice-confirmation`, `run-acceptance-voice` | PR, dispatch or development push | No provider secrets | Isolated. |

## Accepted aside scope (separate from package and physical parity)

- **Accepted:** Core ACCEPT ([7665377902](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638#issuecomment-7665377902)) on `a04709e89ba8e0de94ab61b6dc27c45f2074600f`, tree `db730f04`, parent `f2a9e96f`, branch `claude/voice-aside-holds-h1h2`. Scope: the aside-resume slice (R), H1/H2 pins and negative controls. N1 is restored but unpinned (non-blocking).
- **Baseline it was judged on:** the isolated candidate lineage `f2a9e96f`, not development `44cff619`. It is not merged, not staged and not physically accepted.

## Browser-tier turn controls (V1–V2, provider-free)

New spec `e2e/voice-turn-controls.spec.ts`, run under the voice guard config. The harness gets an armed turn script (`POST /harness/turn-script`, refused under render smoke). The scripted Flux STT then emits StartOfTurn, interim, EagerEndOfTurn, TurnResumed and EndOfTurn, keyed on the microphone PCM the real browser sends. The default harness path is unchanged.

| Control | Asserts |
|---|---|
| Pause 400 / 800 / 1200 ms | one final carrying the full utterance; one eager; no TTS before the final; the fragment reply is never synthesized; the transcript holds one user row and one assistant row; stale audio frames 0; no external egress |
| Mid-turn correction | the reply follows the corrected request; the first-half reply is never synthesized; the same transcript and egress checks |
| Overlap (barge-in during the reply) | the second StartOfTurn arrives after the first TTS; the second reply is synthesized; stale frames 0; the user rows are the two utterances in order |

Results on this candidate:

- 5/5 passed, then 15/15 with `--repeat-each 3`.
- First TTS after the final, in ms:
  - pause 400: [141, 17, 18]
  - pause 800: [16, 14, 16]
  - pause 1200: [18, 16, 18]
  - correction: [18, 17, 16]
  - overlap: [24, 24, 24]
- One speculative model run per pause was prepared and never heard.
- Negative control: the harness was changed to emit a final instead of an eager for the fragment, and 4 tests failed as intended. The harness was then restored.
- Full guard config with both specs: 8 passed and 6 skipped. The 2 known failures are the held-candidate items above.

This is fixture evidence of turn arbitration only. It is not acoustic or human evidence, and it certifies nothing.

## Matched PCM-versus-WebRTC comparison on one build (V4–V5 prep, provider-free)

**Parity finding.** Development already carries the matched live test in `e2e/voice-duplex-browser.spec.ts`, and it is byte-identical to #610 `6e0a09ee1`. It also carries the Front render witness in `apps/web/app/e2e/voice-duplex/harness.tsx`. But it imports `backend/tests/e2e/attribute_rendered_voice.mjs` and calls a harness seal endpoint, and development has neither, so the test cannot run there. This candidate carries the missing pieces forward:

- `attribute_rendered_voice.mjs`: #610's matured matcher `b83ab07a7` (native 44.1/48 kHz clock and synthetic-fixture edge splits), plus `6e0a09ee1`'s fail-closed `attributionEvidenceIssues` screen, which the development spec imports.
- `matched_voice_sample_clock.mjs`, unchanged from #610.
- `matched_voice_evidence_diagnostics.test.mjs`, from #610. Its rate case moved from 44100 to 32000, since 44100 is now supported.
- Harness, render-smoke mode only:
  - a bounded server-side copy of reply-tagged outbound PCM per capture (both arms), and `POST /harness/reply-reference/{id}/seal`, which accepts only the cancelled reply followed by a later one;
  - distinct chirp tones per reply context (330 and 523 Hz, 10 ms fades, the #610 fixture shape);
  - a long first reply, so it is still playing when the interrupt arrives.
- The default harness path is unchanged.

**Comparison lane.** The new spec `e2e/voice-matched-comparison.spec.ts` is opt-in (`VOICE_SCRIPTED_RENDER_SMOKE=1 VOICE_MATCHED_COMPARISON=1`).
- Both arms share one harness process, one web server, one browser build, one fixture and one render witness, and run in ABBA order.
- Each trial interrupts the first reply, sends a replacement turn, seals the reference, and attributes every audible render window by correlation.
- It records the source SHA, browser build, harness health and a fixture digest over the harness and matcher bytes.
- It gates on complete attributed evidence for both arms and on no old audio after the replacement. No latency threshold is applied.

**Result (local, exact tree of this commit, fixture digest `ce4d5136…`, 5 repeats per arm, ABBA order, Chromium 158, 44.1 kHz render clock):**

| Arm | Trials | Attributed | Interrupt residual (ms) | Replacement onset after trigger (ms) |
|---|---|---|---|---|
| Gravitre PCM | 5 | 5 | 13.1, 23.9, 15.2, 23.9, 23.9 | 888–920 |
| WebRTC (native) | 5 | 2 | 119.9, 119.9 | 728–744 |

The other three WebRTC trials fail closed:
- twice on an ambiguous window at the cut edge;
- once on a continuity gap inside the replacement reply.

An earlier 5-repeat run on the same files, from a working copy, gave PCM 5/5 and WebRTC 0/5. On the WebRTC path the old reply stops abruptly in the server track, about 70–120 ms after the trigger, with no fade. The rendered transient often matches neither source within the #610 thresholds. The PCM page fades on cut. The matcher was not loosened. The comparison is wired and reproducible on one build. The WebRTC arm is unstable at the cut: it needs either a cut fade in the server track or a separately calibrated matcher before its numbers are comparable. Both are Voice-owned follow-ups, and neither changes the PCM baseline. Where the WebRTC arm does attribute, its residual (about 120 ms) is above PCM's (about 13–24 ms) on this fixture. That is a fixture observation, not a qualification result.

**Follow-up: WebRTC lane fairness and an identity-free measure.**

The harness's native sender did not flush queued playout on interruption. The WebRTC candidate sender does: `livekit_candidate.py` calls `clear_queue()` on `speech.interrupted`. So the old reply drained from the harness queue, which accounts for the earlier ~120 ms. The harness now mirrors the candidate. With the flush, render stops about 76–80 ms after the trigger, which is mostly browser jitter buffering. It is followed by a ~15 ms decaying Opus concealment tail (RMS 437 down to 0) that matches neither source, so the strict matcher still fails closed (0/5). The tail was not relabelled.

The spec now also reports `audibleUntilQuietMs`, the identity-free audible span after the trigger. It is report-only and outside the gate.

| Arm | Attributed | Attributed residual (ms) | Audible span after trigger (ms) |
|---|---|---|---|
| Gravitre PCM | 5/5 | 19.5–26.2 | 11.6 (all 5) |
| WebRTC (flushed like the candidate) | 0/5 | none | 84.2–87.1 (all 5) |

The remaining first failures on the WebRTC arm:
- the unattributable post-cut codec tail (3/5);
- a ≥4 ms audible dropout inside the replacement reply (2/5).

The tail would need a sender-side fade, which belongs in the WebRTC candidate, not in the fixture.

Guard regression with the new harness:
- default mode: 8 passed, 7 skipped;
- render-smoke mode: 6 passed (including all three matched render-startup arms), 9 skipped.

In both modes the only failures are the 2 known held-candidate items. Seal endpoint subprocess tests pass (4/4). Attribution unit tests pass (16/16).

This is fixture evidence of the comparison wiring. It is not acoustic, human or live evidence, and it certifies nothing.

## Held transport slices: parity check and exact-head red/green (runtime candidate, not on development)

**Base re-pinned.** Development is now `3656ca0f` (tree `e2122a67`). The 3 commits since `44cff619` touch no Voice path, and they are merged into `claude/voice-track-a` without force.

**Why.** Development's own voice guard expects two behaviours that only the held review candidates provide:
- `live_acoustic_analysis_calls == 0` needs slice 1 (`17168991`);
- the strict recovery check needs slice B (`afc919d7`).

The directive allows carrying the turn-barrier and reply-binding work forward only after a parity check, so the slices were cherry-picked in order (1 → A → B) onto the test-tier head. They are kept as a separate runtime stack so each part can be reviewed and rolled back on its own. The only conflicts were in the test harness, resolved as a union of both sides.

**Parity against what development already has:**

| Installed on development | Slice A barrier / B binding | Verdict |
|---|---|---|
| Utterance gate (filler finals dropped before the brain) | The barrier releases a held stop when the gate dropped the only final (`filler_finals_dropped`), so there is no deadlock | compatible |
| `ExternalUserTurnStopStrategy(wait_for_transcript=True)` | The barrier holds a provisional stop until the final, and drops a duplicate stop after one is forwarded | stricter ordering; duplicate-stop suppression is new |
| Flux turn-index replay fence (`flux_stt.py`) | The barrier also drops an exact (user, timestamp, text) final replay | redundant second fence, harmless; the V2 duplicate-final control still fails with the source fence disabled |
| Speculative coordination (eager → prefetch) | The barrier sits **after** `speculative` and before `user_agg`. Eager frames still reach prefetch: one speculative run per pause is still observed | compatible |
| Confirmation hold (`_hold_bare_confirmation`, in the cognitive LLM) | Runs after the aggregator commits; the barrier does not touch it | no stacking; slice A carries no final-turn-stability hold |
| Audio stamp (`ReplyAudioStampProcessor`) | B binds each TTS context to its reply **before** synthesis. Strict mode (production default; injected adapters only when asked) drops unbound audio | narrows VS03's compatibility path in production; VS03 `audio_binding` tests still pass |
| Callers: router, WebRTC candidate (`livekit_candidate.py`), scenario harness, e2e harness | New keywords have defaults. Both transports get the same barrier and strict binding, so the matched lanes stay matched | compatible |

**Exact-head red/green (local, provider-free):**

| Head | Voice unit + scenario suites | Default guard (what the hosted guard runs) | Render-smoke guard | Matched comparison (5 per arm) |
|---|---|---|---|---|
| Test tier `89fcea07` | 1747 passed, 13 skipped | 8 passed, **2 failed** (the two held items above) | 6 passed, 2 failed (mic-driven tests; harness-mode mismatch, now skipped in that mode) | — |
| Stacked runtime `fbc61cbb` (tree `115d3d29`) | 1797 passed, 13 skipped | **10 passed, 0 failed** | 6 passed, same 2 mode-mismatch failures | PCM 5/5 attributed (10.8–23.9 ms; 11.6 ms audible after the trigger). WebRTC 0/5 attributed (75–102 ms audible after the trigger), failing closed on the codec tail or a replacement-reply dropout |

On the stacked head the turn controls still pass 15/15 over 3 repeats, with the same timings (first TTS 13–29 ms after the final).

**Status.**
- Runtime candidate, held.
- Not proposed for development until an **independent** Voice runtime review accepts each slice. The slices were authored by the former Voice session; this lane did not author them and will not self-approve.
- Rollback: revert B, then A, then 1, in reverse order.
- Slice 1 changes a runtime default: the acoustic tap stops running.

### Independent review (Core, #638 7668439815) and follow-ups

Core reviewed the original commits independently and gave Core's concerns only; this is not a merge approval.

| Item | Core verdict | Follow-up |
|---|---|---|
| `9123852a`, `5d10c507` (test tier) | no objection | Nit: the guard paths omitted the comparison spec and `.mjs` modules. **Fixed** in `91d5ed5a`: paths added, and the guard now runs the provider-free attribution unit tests (16/16) |
| Slice 1 `17168991` | no objection; nothing reads the tap's signals | — |
| Slice A `b8d39982` | no objection; it narrows dispatch | — |
| Slice B `afc919d7` | no governance objection; `strict_generation` on by default is a runtime default and needs the Voice owner's sign-off | Nit: use `|=` for `recovery_retired_contexts`. **Fixed** in `6cd3fee2` on the held branch. Behaviour is unchanged today, and a new test fails with the old assignment |

Core's checks:
- `afc919d7`: 1727 passed, 1 skipped;
- `5d10c507`: harness 4/4, diagnostics 16/16;
- knockouts for the duplicate stop, the recovery token and once-only recovery each fail tests.

**Voice owner sign-off on the `strict_generation` default (slice B): accepted for the candidate.**

Rationale:
- Fail-closed on unbound audio is the directive's own rule: no missing or unbound audio can certify a rendered reply.
- Both transports (PCM route and WebRTC candidate) get the same binding, so the matched lanes stay matched.
- Injected test adapters keep their explicit contract.

Limits:
- This sign-off is not a landing.
- Integration into development still needs the established non-force process and coordinator approval.
- The `|=` follow-up and the harness-conflict union were written by this lane and still need Core's look.

**Final held head** `claude/voice-track-a-held-transport` @ `6cd3fee2`:
- Voice unit + scenario suites: 1798 passed, 13 skipped;
- default guard: 10 passed, 0 failed.

## V2 browser controls, second set: backchannel and duplicate final (provider-free)

These are two new turn-script modes in `e2e/voice-turn-controls.spec.ts`, which now has 7 controls.

| Control | Asserts | Negative control |
|---|---|---|
| Backchannel: "mm-hmm" 400 ms into the reply | The reply is never cut (`data-interrupted-reply` stays -1); 0 stale frames; one model run; user rows contain only the original request; one assistant row with the full reply; no egress | Using the real interruption phrase instead of "mm-hmm" fails (the reply is cut) |
| Duplicate final: an exact retransmission (same text and timestamp) | One model run; synthesized text equals one reply; one user row and one assistant row; 0 stale frames; no egress | A distinct final 100 ms later fails (two model runs) |

Scope and observations:
- **Downstream fence only.** The harness emits frames after the Flux adapter, so the duplicate-final control exercises the downstream defence. The adapter's own turn-index fence is pinned by the unit control in `test_flux_partial_bridge.py`.
- **No barrier needed.** The control passes on the test tier, without slice A's barrier, so development already absorbs an exact downstream retransmission.
- **Same-instant distinct final.** A *different* final arriving at the same instant as the first was dropped entirely. Flux finals carry turn indexes, so this is not a realistic sequence. It is recorded as an observation, not a defect.

Results:

| Head | Turn controls (7 × 3) | Default guard |
|---|---|---|
| Test tier | 21/21 | — |
| Held stack `b541a448` | 21/21 | 12 passed, 0 failed |

Still not covered at the browser tier: the STT fallback provider itself (needs a non-Flux route). Reconnect is covered in the next section, and STT failure mid-session in the held slice C section.

## V2/V4 reconnect after a mid-reply drop (provider-free)

Gap found:
- The existing strict reconnect test mocks the socket. It proves client-side fencing of stale audio across a reconnect, but no server state.
- The server's heard-text cut on disconnect (`reconcile_on_disconnect`) had only unit coverage.
- No browser control showed a real socket dropping mid-reply and the same conversation being resumed.

The control is an eighth turn control in `e2e/voice-turn-controls.spec.ts`. It is test-only and makes no `apps/web` change:
1. A ten-sentence reply (about 2.4 s of tone) starts playing.
2. About 1.2 s after the first synthesis, the browser closes the socket.
3. The browser opens a new socket. The harness resumes the same conversation, which is armed through `POST /harness/turn-script` with mode `resume` and accepted only for a conversation the harness seeded.
4. The follow-up turn ("what did you just say") runs on the new socket.

It asserts:
- The server's disconnect decision used the browser's playback reports (`heard_source: client_playback`), marked the reply as truncated, and rewrote the stored row.
- The stored assistant row is a non-empty prefix of the reply plus the truncation marker.
- The follow-up turn's model history contains that heard row and never the full reply.
- Rows are user: [request, follow-up] and assistant: [heard, follow-up reply].
- 0 stale frames and no egress.

Harness changes:
- The heard-history flag (`voice_playback_grounded_history_v1`) is set per socket. Its production default is unchanged.
- The disconnect decision is recorded in `/harness/state`.
- Model history is recorded per query.

Negative controls:
- With the flag off for the drop socket, no decision is recorded and the control fails.
- With that gate also removed, the full reply (341 characters) is stored and the stored-content check fails on its own.

Results:

| Head | Turn controls (8 × 3) | Default guard + turn controls | Heard prefix |
|---|---|---|---|
| Test tier `d0970b5f` | 24/24 | 10 passed, 2 failed (the two known held-candidate items) | 59–224 of 341 characters |
| Held merge `2fccf1e1` | — | 13 passed, 0 failed | 59 of 341 characters |

Limits (not a pass on these):
- **Sentence granularity.** The harness TTS emits no word timings. The server never over-claims, so a partly played sentence counts as unheard, and heard text resolves to whole sentences. The first version used two long sentences and flaked for this reason: the browser reported 680 ms played, and the server stored "did not hear this reply". The control now uses short sentences. Word-level heard text needs real TTS word timings (live).
- **Audio binding is unverified.** The decision reports `audio_binding: unverified` on both heads: some reply audio was credited without the reply's stamp. Strict generation binding is only on for production TTS or `strict_injected_tts_generation`. Under the directive, this control does **not** certify the cut. It proves only that stored and recalled history follows the browser's reported playback.
- **Clean close.** The drop is a socket close from the browser toggle, not a network partition.

## STT failure mid-session: held slice C (runtime candidate, not on development)

Finding, reproduced provider-free on the production pipeline builder. When the STT becomes permanently unusable, as a provider STT does when its socket drops for good:
- Pipecat's default unusable-processor policy is CONTINUE, so the pipeline keeps running around the dead STT.
- The socket stays open, and the browser's audio keeps arriving (192 KB over 6 s) with nothing transcribed.
- `runner.run` never raises, so the router's Nova-3 fallback is never reached. That fallback only covers failures before the session runs. Pipecat's cancel tears the transport down and closes the socket, so a same-socket fallback after a mid-session failure is not possible as built.
- The browser receives only Pipecat's RTVI-shaped error, `{"type":"error","data":{"error":…,"fatal":false}}`. The client reads a top-level `error`, so it shows the generic "Voice session failed". It treats the error as retryable and waits for a close that never comes, so its reconnect ladder never runs.

Slice C (`070d70cd`, held branch only):
- On an unusable-STT pipeline error, the session sends one top-level error with the non-terminal class `stt_unavailable`, then cancels the task.
- The cancel closes the socket, so the browser reconnects.
- Other processors are unchanged.

Evidence:

| Check | Result |
|---|---|
| `test_stt_liveness_harness.py` (subprocess, harness mode `stt_unusable`) with only the pipeline change reverted | Red: no classed error, socket held open |
| Same test with slice C | Green: one `stt_unavailable` error, server close, runner returned, no model run, no egress |
| Negative control in the same file (healthy scripted turn) | No error and no close |
| Voice unit suite (`tests/services/pipecat_voice` + PCM recovery) | 1743 passed, 1 skipped |
| Scenario + render + liveness subprocess tests | 57 passed |
| Browser default guard + 8 turn controls | 13 passed, 0 failed |
| Lint | Pipeline findings equal the base set; the new test file is clean |

Not covered (owed):
- **Reconnect lands on Flux again.** The next socket starts on Flux. Whether a reconnect after `stt_unavailable` should start on the fallback provider is a design decision for the coordinator. Making it so needs a client-visible hint or a server-side memory.
- **TTS failure.** Now covered by slice C2 (next section).
- **Client display.** Front shipped `8c9628d08` on development: the client now reads `data.error` from RTVI errors, so the reason is shown rather than "Voice session failed". Non-fatal RTVI errors stay visible, deliberately: until slice C lands, they are the only sign that the STT died. Front ran local tests only; Voice did not review it.
- **Not verified live.** A real Deepgram drop and real Flux reconnect behaviour need live use, which needs approval.

## TTS failure mid-session: held slice C2 (runtime candidate, not on development)

Finding, reproduced provider-free on the production pipeline builder. When the TTS becomes permanently unusable after a normal user turn:
- The socket stays open and mute.
- The browser still receives `assistant_turn.complete`.
- The full reply is stored as the assistant's message, although no audio was produced.
- With heard history on, the outcome is the same. A session the server ends itself never fires `on_client_disconnected`, so the heard-text reconcile never runs (the recorded decision list is empty).

Slice C2 (`a3de08b8`):
- The liveness handler now covers the TTS too. It sends one top-level error with the retryable class `tts_unavailable`, then cancels the task, as the STT path does.
- With heard history on, it first runs the same disconnect reconcile. The unspoken reply is then stored only as a marked stub (`[interrupted: …]`), never as heard.
- Heard history's production default (off) is unchanged. With it off, the full reply is still stored, as before, and the coordinator owns that default.

Evidence:

| Check | Result |
|---|---|
| TTS tests with the slice C pipeline (STT-only liveness) | Red: no TTS error, socket open, full reply stored |
| With TTS liveness but without the reconcile | Heard-history test red: no decision, full reply stored |
| With slice C2 | 4/4 green (STT failure, healthy-turn control, TTS failure, TTS failure with heard history) |
| Voice unit suite + PCM recovery + scenario + render + liveness subprocess tests | 1802 passed, 1 skipped |
| Browser default guard + 8 turn controls (held) | 13 passed, 0 failed |
| Lint | Equal to the base set |

Development re-pinned at `8c9628d0` (merged into the test tier as `b4d2e3d1`). The Voice-adjacent changes since the last pin are Front client files only, including Front's RTVI error display. After the merge:
- Test-tier browser tier: 11 passed, plus the same 2 held-candidate failures.
- Test-tier voice unit suite: 1692 passed, 1 skipped.

Not covered (owed):
- **Other processors.** Liveness covers the STT and TTS only.
- **Reconnect provider.** After the error, the reconnect still starts on the primary provider; this is a coordinator design call.
- **Not verified live.** Real ElevenLabs and Deepgram failure behaviour has not been tested.

## C2 follow-up after Core's review (held `e1b0559e`)

Core accepted slice C2 with three findings (#638 7676307657).

- **F1 (medium), closed.** If a later reply produced no audio, the disconnect reconcile looked at the last reply that did produce audio. The unspoken later reply was then stored in full. The reconcile now checks the current reply first: if it has text, no sent or generated audio, and is not an aside, it is stored as `[interrupted: the user did not hear this reply]` with `heard_source: no_audio_produced`.
  - Unit control (stamped frames, as in production): red without the fix, green with it.
  - Subprocess control (TTS fails on turn 2): turn 1 stored in full, turn 2 stored as a marked stub, one decision.
- **F2 (low), closed.** The reconcile before cancel is bounded at 2 s. A failure or timeout is logged and the session still ends.
- **F3 (low), owner decision: no change.** With heard history off (the production default), the full unspoken reply is still stored, as it was before C2. Changing that is a default/flag decision, and the coordinator has said no flag changes. It stays a coordinator call.

Reconnect acceptance (coordinator 7669250245), on fixtures:
- A healthy session stays open, with no error.
- A failed speech session emits exactly one retryable error and closes with code 1000. Front's client reconnects on a non-intentional close.
- The next session is healthy, and `session.ready` names the same provider (`flux`, no fallback). Provider selection is unchanged.

Evidence on `e1b0559e`:

| Check | Result |
|---|---|
| Liveness subprocess tests | 6/6 |
| Voice unit + PCM recovery + scenario + render + liveness | 1805 passed, 1 skipped |
| Browser default guard + turn controls (held) | 13 passed, 0 failed |
| Lint | Equal to the base set |

The event and measurement contract for Front is posted on #638 (7677663023), pinned to `e1b0559e` by tree and blob ids.

## Landing on development

The held stack (`e1b0559e`) is merged with development (`37bf9860`) in the landing candidate. It touches no `apps/web` file, no migration, no flag default and no provider selection.

- Full backend suite, 4 workers, on both trees. Development (`37bf9860`): 17 failed, 9 errors, 17416 passed. Landing candidate: the same 17 failures and 9 errors, plus one lint failure.
- The extra failure was Voice's: `test_no_unguarded_dict_coercion` flagged `voice_qualification_profile.py` reading `effective_flags` without the guarded helper. It is fixed in held `a9184d67` (same result for a dict, `{}` for a malformed value). Lint and Voice tests on the final tree: 1948 passed, 1 skipped.
- The shared failures are outside Voice. They are in the Redis queue integration tests (no Redis here), Nexus portable goal, MSP owner create, connector catalog and output contract, the email and pending-write scenarios (text and voice modes alike), and platform-execution outcome bias.

## Closure (Voice, Track A)

Closed means proven on fixtures on this build, never certified. NOT RUN means it cannot be done in this environment, and the blocker is named.

| Item | State | Evidence or blocker |
|---|---|---|
| VS01–VS04, VQ01 | Closed | Sections above |
| Held aside slices and Core H1/H2 | Closed, reviewed | Core 7669012939 |
| Slice C (STT liveness) | Closed, reviewed | Core 7669394858 |
| Slice C2 (TTS liveness) + F1/F2 | Closed, reviewed | Core 7676307657; follow-up `e1b0559e` |
| F3 (default-off storage) | Owner decision: unchanged | Coordinator owns flag defaults |
| V1–V2 browser turn controls (400/800/1200 ms, correction, overlap, backchannel, duplicate final) | Closed on fixtures | 13/0 on the held build |
| V2/V4 reconnect and heard-only history | Closed on fixtures | Reconnect section; same provider after reconnect |
| Front event and measurement contract | Delivered | #638 7677663023 |
| V0 hosted effective configuration | NOT RUN | Needs a live hosted session's `session.ready`; no production access |
| V1–V2 with real Flux timing | Run (paid, owner-approved to verify fixes); not certified | Paid verification section below. Flux reports a spoken start ~430–630 ms after onset |
| V3 signed-in PCM → Core joined gate | NOT RUN | Needs the joined-progress fixture server, which is not in the repository, and the Core/Nexus joined build |
| V4–V5 live matched run | Run; FAIL on one gate | Graded run 49189383923 (`17e010ca3`, onset hold off): reconnect 6/6, PCM spoken cancel 3/3, native 3/3; WebRTC spoken cancel 0/3 (work cancelled 536–574 ms, deadline 500 ms) |
| V4–V5 blind human scores | NOT RUN | Needs human raters |
| V6 fit into #611 QA30 | NOT RUN | QA30 owner's gate |
| V7 physical (barge-in stop ≤300 ms p95, first meaningful audible ≤500 ms p50, plan-only ≤5 s p50, five exchanges, 20-minute iOS Safari and desktop, correction/approval/reconnect, stressors, independent review) | NOT RUN; run kit ready | Owner approved live provider use for V7 only. Needs devices and a person: `docs/delivery/voice-v7-physical-run-kit.md`, scored by `backend/scripts/voice_v7_physical.py` (15 tests) |
| Pause-on-onset (`voice_onset_hold_v1`) | Landed, default off | Core accepted with the flag off. Turning it on is a separate decision after V7 |
| Other processors' liveness; real ElevenLabs/Deepgram failure behaviour | Not covered | Out of slice scope; live behaviour needs credentials |

## Paid verification (V1–V5), 2026-12-13/14

Owner approved paid runs of the existing acceptance workflow to verify fixes,
one run per fix batch, latency first. No new credentials, flags in
deployments, production or managed changes. Evidence is the log-safe trial
summary in each run's job log (codes and timings only); recordings and
transcripts stay in the private artifact.

| Run | Build | Onset hold | Reconnect | Spoken cancel PCM / WebRTC | First filler p50 | First answer p50 |
|---|---|---|---|---|---|---|
| 49045129738 | `436888c8b` (before) | off | fail reps 2–3 | 2/3 / 0/3 | first speech 2697 / 2366 ms from input end | n/a |
| 49165777172 | `1230b4739` | on | 4/6 | 3/3 / 0/3 | ~1.3 s | ~8.2 s |
| 49170205574 | `9f4913347` | on | 2/6 | 3/3 / 0/3 | 1063 ms | 4939 ms |
| 49174773721 | `bc1b0e383` | on | 3/6 | 3/3 / 0/3 | 986 ms | 4842 ms |
| 49179574536 | `bb08f6b11` | on | 6/6 | 3/3 / 0/3 | 1714 ms (slow env) | 9622 ms (slow env) |
| 49183832191 | `b27cd2942` | off | 3/6 | 1/3 / 0/3 | 1122 ms | 7058 ms |
| 49189383923 | `17e010ca3` (graded) | off | **6/6** | **3/3** / 0/3 | 1038 ms | 4819 ms |

Findings:
- Reconnect re-asks answered "it's in my previous message". Fixed by
  answering a repeated spoken content request without the earlier answer in
  the model's view (`spoken_repeat.py`), never for actions and never hiding an
  approval read-back, an action outcome or a refusal; matcher accepts
  transcription drift only. Core accepted (#638 7682828158, 7684194584).
- Deep acknowledgement delay now runs from the confirmed turn (Core accepted).
- Pause-on-onset holds reply audio ~300 ms after onset on PCM (vs Flux at
  ~430–630 ms); PCM spoken cancel passed 3/3 in every run with it on.
- WebRTC spoken cancel: the original work is cancelled only when Flux reports
  the user (536–628 ms), past the 500 ms work-cancel deadline. Not fixable by
  the hold without cancelling on unconfirmed speech. Open: owner decision.
  **Update 2026-12-18:** owner decision received: fix it, keep the 500 ms
  limit, never count a pause as a cancellation. Reproduced offline (WebRTC
  529/531 ms, PCM 474/475 ms, p50/p95). The hold now stops the audio earlier
  but the work-cancel still misses by about 30 ms; first stage over budget is
  speech confirmation. OPEN. See the consolidation ledger,
  `branch-consolidation-20261216/README.md`, Voice lane entry of 2026-12-18,
  which also records the low-usage route and its Core review fixes.
- Latency (graded run, p50): brain pre-LLM 1448 ms, model first token 2024 ms,
  first answer audio 4819 ms after speech end; filler 1038 ms. The 500 ms
  first-audible target needs an owner decision on what counts and from when.

