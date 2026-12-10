# FRONT-007.D1 and D3 · Phone Driving mode and Pipecat

**Activation status: blocked.** Front can implement and test the state mapping below behind the existing gate. The default socket permits a spoken confirmation of a staged write. It cannot be exposed as Driving mode until the server enforces waiting-only approvals. D3 also needs an authenticated last-conversation selection. Publishing this interface does not authorize activation.

Reviewed engine baseline: development `8a063d229ec4a2930bdade8ce15c1d6b0f94e9b2`, backend tree `ad2823b989636e4ac48bc50f893d2aa39c053774`, Pipecat 1.12.0. This contract complements [the mobile acceptance rows](FRONT_007_DRIVING_AND_AUTOMOTIVE.md).

## Open, converse, close

Open a secure WebSocket to `/api/voice/pipecat/ws` with the existing signed-in user's bearer token in the Authorization header. Query parameters are optional strings: `org_id` (request the active workspace), `conversation_id` (known conversation to continue), `agent_id`, and `voice`. There is no Driving flag. Admission checks identity, workspace, seat and agent scope. Wait for `session.ready` before streaming. Its contract fields for this consumer are `type:"session.ready"`, `org_id`, `conversation_id`, `media_transport:"websocket_pcm16_json"`, `tts_output_sample_rate` and `write_confirm_policy`. Ignore additional capability and diagnostic fields. Without a conversation ID the route mints one; a ready frame alone does not establish a saved conversation.

Send continuous microphone audio as JSON with `type:"audio"`, `pcm16_b64` (base64 PCM16), `sample_rate:16000`, `num_channels:1`. The server turn strategy detects end of speech and submits the utterance. No tap, text submission or client end-of-speech packet is required. Keep capture active during answers for barge-in. Render received `audio` frames using their `sample_rate`, `num_channels`, `pcm16_b64` and connection-relative `reply_id`. On `speech.interrupted` (`interrupted:true`, `tts_provider`, optional integer `reply_id`, optional/null `playback_offset_ms` and diagnostic text), flush the interrupted playback and discard subsequently arriving audio for the cut reply. Do not show draft text. Bind callbacks and reply IDs to the originating socket; discard old-generation callbacks on reconnect.

To end, stop capture, flush local playout and close the WebSocket normally (1000). Invalidate outstanding callbacks. There is no required application-level end packet or saved-history acknowledgment. Resume a **known** conversation by reconnecting with its ID and workspace under current authentication.

## Phone state mapping

These are client presentation states. The six RTVI start/stop markers below have exactly the discriminator fields `label:"rtvi-ai"` and `type`; they carry no conversation or playback ID.

| Phone state | Input and transition |
|---|---|
| Listening | After `session.ready` and local mic/route readiness, listen. `user-started-speaking` and `user-stopped-speaking` mark the user's turn boundaries. Return to listening when active playout drains and capture is available. |
| Thinking | `bot-llm-started` starts model processing. `bot-llm-stopped` ends that phase, including on error. It supplies no completion or action receipt. |
| Speaking | `bot-started-speaking` and `bot-stopped-speaking` describe server output. Drive the audible indicator from active local playout as well; queued audio can outlast the server marker. |
| Paused | A phone call, loss of audio route, or unavailable mic is a native interruption. No socket event carries the phone's pause reason. Front owns the native callback, stops capture/playout, and resumes only after the route and authorization are usable. This differs from pausing a spoken reply. |
| Ended | Use local user termination or the WebSocket close callback (close code and reason where supplied). No wire event named `ended`. An unexpected close can enter recovery; invalidate old audio immediately. |

Pause/end override late speech or model markers. A nonfatal turn error ends the pending answer; listening can resume if the session, microphone and audio route remain usable.

## D3 · “Continue my last conversation”

Today the socket accepts an already selected conversation and returns its ID in `session.ready.conversation_id`. Ordinary speech can resume a paused reply **within** a conversation. The route has no contracted voice command that selects the user's latest conversation and returns a resolved ID. Front must not simulate selection by treating a newly minted ID as the requested history. D3 needs Voice intent recognition, Core's authenticated selection scoped to actor and workspace, and an observable success carrying the selected ID. Empty history, loss of access, and ambiguous selection require explicit spoken outcomes. Nexus owns any recap of the authorized context.

## Approvals and wording

Driving requires waiting-only narration, e.g. “An approval is waiting. Saved for when you’re parked.” A spoken “yes” must never approve, dispatch, or retry a pending action. The existing general Talk engine advertises `write_confirm_policy:"nl_yes_same_path_as_text"` and can bind an affirmative to an approval read back on the current conversation. Client filtering of answer text cannot enforce a server execution policy. Voice and Core must supply and verify an enforced Driving policy before Front enables this entry point.

Speak answers over audio. While driving, display only state; retain authenticated history for later. No prompt, error, fallback or approval wording may ask the driver to pick up, unlock, read or tap the phone. The current route has no Driving-specific wording guarantee. If audio is unavailable, pause; never substitute a visual answer. These requirements apply to generated replies as well as fixed prompts.

## Failures and offline controls

Admission can emit a flat `{"type":"error","error":"…","error_class":"…"}` before closure (for example `auth`, `forbidden`, `not_enabled` or `not_configured`). A ready session can separately lose fresh workspace authorization before history use. For both denied and unavailable decisions the signed control observed:

```json
{"label":"rtvi-ai","type":"error","data":{"error":"I couldn't finish that just now. Try it again in a moment.","fatal":false}}
```

The prior authorized reply emitted `assistant_turn.complete`, audio with `reply_id:1`, and `bot-stopped-speaking`. After each refused turn the last three observed frames were `bot-llm-started`, `bot-llm-stopped`, and the error above. In the ten-second response capture there was no assistant completion, new audio, or replay of ID 1. Treat the turn as unsuccessful; never infer delivery, approval or an automatic retry. The wire wording is shared by both refusal reasons.

For offline Front reducer tests, replay the ordered markers above, then inject an old-generation playback callback after close and verify the ended/paused state persists. For backend controls, from `backend/` in the pinned test environment run:

```sh
python -m pytest -q tests/services/pipecat_voice/test_flux_partial_bridge.py tests/services/pipecat_voice/test_interruption_correctness.py tests/services/pipecat_voice/test_current_workspace_history.py tests/services/pipecat_voice/test_reconnect_and_approval_contract.py
```

Sources: `backend/app/routers/pipecat_voice.py`, `backend/app/services/pipecat_voice/{pipeline,json_audio_serializer,interrupt_reporter,cognitive_llm}.py`, Pipecat 1.12.0 RTVI message models. Synthetic socket observations cover protocol behavior. Device routing, lock/call recovery, physical interruption p95 ≤300 ms, and hands-free Driving acceptance require their own evidence.
