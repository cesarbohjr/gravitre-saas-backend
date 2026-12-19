# Paired voice execution protocol

The controller is `scripts/voice_paired_live.py`; the execution job is
`paired-runtime-readiness` in `voice-gates-2-3.yml`. It uses the exact checked-out
PR head, the pinned acceptance database, an Auth-verified smoke actor and an
explicitly internal smoke organization. It does not deploy or select an engine.

## Transport and provider scope

Both paths use the unchanged production `build_pipecat_voice_task`: live
Deepgram, Gravitre's cognitive bridge and Anthropic, then live ElevenLabs.
Pipecat uses an actual authenticated loopback WebSocket. LiveKit uses native
RTC audio and the existing candidate adapter against a hash-verified, ephemeral
loopback LiveKit server. This compares transports, not independent orchestration
engines. The controller WebSocket is not the production HTTP router.

One fixed synthetic speech recording is generated once and replayed unchanged.
The same PCM hash applies to every trial. No private user speech is used.
Subsequent executions download the immutable recordings from run `41134456513`
and check both PCM hashes before playback. They fail if the artifact is absent
or altered; they never silently synthesize a different input on a rerun.

## Matched scenarios and criteria

Each transport runs baseline, interrupt control, spoken cancel and reconnect.
If its baseline fails, dependent interruption/reconnect scenarios are marked
NOT RUN and the overall execution fails; a spoken error is not a valid reply to
interrupt or a meaningful conversation to restore. This saves unnecessary
provider calls without relaxing any required gate.

Reconnect creates a fresh
transport session against that engine's original conversation ID; it repeats
the identical recording. This proves a new session can generate audio for an
existing conversation only. It is not a semantic memory-restoration score.

Baseline/reconnect must yield non-silent generated audio and a live Deepgram
read-back containing the provided welcome-note rewrite (Alex, team, welcoming
sentiment, no configuration/knowledge refusal). An acknowledgment,
startup greeting or canned failure alone does not pass. The interrupt trial
sends the canonical control after generated speech begins. Its original reply
must stop within 500 ms at the receiving PCM boundary. Reply identity separates
a later acknowledgment from the interrupted reply. Physical speaker cutoff and
echo suppression require separate microphone/speaker acceptance.

The spoken-cancel case replays a second, separately synthesized fixed recording
("Cancel it. Do not send anything.") through the actual audio/STT path. It sends
no out-of-band interrupt control. That identical cancel PCM and its digest are
shared by both transports. Original-reply receiver cutoff is reported from both
cancel-speech start and end; the limit is 500 ms after cancel-speech **start**.
The original work token must also be independently observed cancelled. From
2026-12-19 (founder decision) the spoken-cancel work cancel is graded on the
part the runtime controls: within 50 ms of the speech provider confirming the
interrupting turn (the runtime's first non-backchannel classification after
cancel-speech start, minus that classification's own decision latency, which
runs from the turn's opening start-of-turn proposal; other proposals, such as
echo, a backchannel, or one ignored while a classification is pending, are
not consulted), and never later than 1000 ms after cancel-speech start.
Work cancelled more than 20 ms before that confirmation fails: spoken work is
never cancelled on unconfirmed speech. When no confirmation is observed, and
for the control-only case, the earlier rule applies: 500 ms after the start.
The receiver cutoff keeps its 500 ms start-relative limit: it is what the
customer hears, and it is met on WebRTC only with `voice_onset_hold_v1` on.
The inbound transport delay (`interruption_ingress_ms`, checked against the
sent clip's first loud sample, at most 100 ms) is reported for diagnosis and
does not grade. Results graded under an earlier rule are not regraded.
Recording-end timing is diagnostic only. The
control-only case retains its separate 500 ms control-to-cutoff limit. Neither
case alone certifies a business write was pending or prevented.

The final-fence experiment starts a separate loopback-only HTTP fixture process
with its own SQLite WAL ledger. A positive control must produce exactly one
HTTP attempt and one effect. For each stop case, a real worker binds the
original production turn's cancellation token, waits across the actual control
or spoken-cancel ingress, then calls the canonical `begin_write_effect` gate.
The controller never cancels that token itself. Separate-process ledger reads
must find zero requests and zero effects for the cancelled worker. Both
authenticated attempts and effects are retained, so provider-side deduplication
cannot hide an application retry. Wrong actor/tenant and unauthenticated
requests are independently covered by the fixture's real HTTP tests.

This is expressly a final-write-fence integration experiment. It uses the
existing mutating catalog key `gmail.send` only to exercise that gate; the
provider effect is `acceptance.note.create` in a local disposable SQLite file.
No Gmail/email is sent, no vendor credential is provisioned, and no production
tool registry is replaced. It does not substitute for complete confirmation,
HMAC approval, fresh authorization, revocation or vendor-side-effect acceptance.

Latency is measured from input start and input end to first non-silent received
speech, not first RTC silence or first packet. Reconnection additionally records
session start to first speech, including fixed warmup and pipeline startup.
RMS, clipping fraction, audio hashes, WAVs and event-type counts are recorded.
These are signal/content checks, not blinded perceptual quality ratings.

## Independent evidence and incomplete gates

The controller queries durable `audit_events` separately after each session and
records IDs and action names only. It refuses to treat the process-local
`voice_barge_in_write` ledger as an independent provider audit. A truncated query
is identified. Absence of an audit row does not establish absence of a side
effect, so `business_effect_sink_verified` remains false until an independent
controlled connector/provider sink has been exercised and reconciled.

The 115 governed-action regression cases remain a separate layer. They do not
certify a complete speech-to-confirmation-to-authorization-to-provider write.
No customer connector is installed or invoked by this informational experiment.
The existing model router forces OpenAI when `AI_FAILOVER_ENABLED=false`, even
when `PREFERRED_AI_PROVIDER=anthropic`. The isolated job therefore enables its
priority router while explicitly leaving OpenAI and Gemini credentials empty:
Anthropic is the only configured inference provider. No production setting is
changed. The initial run's non-silent spoken errors are not accepted as answers.
Revocation, cancelled/duplicate real writes, seven-capability intelligence,
provider faults, crash recovery, physical audio and human quality review remain
required before final certification. Reports keep `certified: false`.

All failures remain failures. Sanitized diagnostics include exception classes
and stack locations, never provider bodies, keys or raw generated transcripts.
Raw pipeline debug logs stay in the disposable runner and are not uploaded.

## Initial execution checkpoint

Run `41129683591`, source `e0ca9dec9cf2780ea73c15156a172f9f20c95e35`,
returned audio over both real transports. Artifact `13012876954` contains the
shared input PCM hash `5b47a4b2c270a59dbd3238a89b1988f944dd246dd8e2d607a23d15168480d4a0`.
Each session also emitted an error event; independent database reads found no
durable user/assistant messages or conversation audit rows. Its permissive
per-row PASS values are rejected as end-to-end voice evidence. Source
`5bd2530c96c8c7513ecae095d884ff6baa48217f` adds explicit error rejection,
semantic output checks, paired interruption/reconnection and sanitized exception
locations. Source `009410188eac4efb59c5c2087b7a5c75985ef109` corrects the
isolated model-router configuration. Neither correction alone certifies runtime.

A separate direct database check confirmed zero connectors in the smoke tenant.
Full business-write safety remains unexecuted until an isolated provider fixture
is available; an empty audit result is not a substitute.

Run `41132228873`, source `3036d227f43986c0e2dafbe31a120017096eb454`,
artifact `13014460189`, reproduced the failure before any audio/provider work
through the canonical service client. The validity-only request hook confirmed
the correct acceptance host and configured key, a nonempty bearer, and control
characters plus trailing whitespace in headers. No header values were exported.
`Settings` now trims surrounding whitespace from Supabase API tokens, rejects
empty/internal whitespace/control characters, and hides validation input values.
The legacy JWT signing secret is unchanged. A loopback HTTP/1.1 regression uses
the real canonical client and SDK with a newline-terminated fixture credential.

Run `41133238281`, source `0c1102790ddd10aa9713c3033c238d895c1bd5dd`,
artifact `13014077287`, then verified valid canonical headers, real STT, durable
messages and composer/latency audit rows on both paths. The sky-explanation case
still failed: the unchanged source-bound knowledge policy returned its explicit
no-KB/no-web-search refusal. The controller correctly rejected that output and
did not run dependent interruption/reconnection cases. This result remains FAIL.
The next case, `provided_welcome_rewrite_v1`, is a distinct generative task using
only user-provided text, with no external factual grounding requirement. This is
a change of case, not a waiver or relabeling of the failed factual-answer test.

Run `41134087803` exposed an acknowledgment-only capture before durable turn
completion. Source `ad7337311c521b012d2bad2e2cb1c1844e9d6ca3` requires the
canonical `assistant_turn.complete` event for baseline/reconnect captures and
adds actual spoken cancellation. Run `41134456513`, artifact `13017080382`, then
passed all eight matched trials. Shared source PCM hash:
`bd1062d37671b640cf0be2ae4397d3c133bd23131ac2d6f568c1ec1c076e3731`.

| Receiver-boundary measure | Pipecat | LiveKit |
| --- | ---: | ---: |
| Baseline first speech after input end | 4655.30 ms | 2098.57 ms |
| Control to original-reply cutoff | 2.84 ms | 52.25 ms |
| Spoken cancel start to original-reply cutoff | 465.53 ms | 531.58 ms |
| Reconnect first speech after input end | 1998.05 ms | 1760.82 ms |

Each baseline wrote two durable messages; reconnection observed both prior
roles and grew each conversation from two to four messages. Both spoken cancel
transcripts were classified as reject by the canonical classifier. These are
single-trial observations on one fixed generative case, not an engine-selection
benchmark, physical acoustic cutoff, semantic memory score or complete Gate 3.

Pinned-recording run `41136278659` on `b4fb667`, artifact `13017297749`,
retained both source PCM hashes and passed seven of eight scenarios. LiveKit
spoken cancellation failed its 500 ms end-relative cutoff: 793.58 ms. This
failure supersedes any claim that the earlier single successful trial establishes
reliable cancellation latency. All four stopped workers still hit
`write_commit_interrupted`; the independent sink recorded zero attempts and
effects for those workers, with one positive-control attempt and effect.
The candidate now flushes native RTC playout when the canonical pipeline emits
`speech.interrupted`, covering spoken ingress as well as RTC control ingress.
That change requires a new paired live run; it is not certified by inspection.

Runs `41137586224` (`3032f713`) and `41137867111` (`7b53079d`)
then passed all eight pinned scenarios after the native RTC flush change.
The latter also passed a real acceptance-database repository race: one retired
positive-control assignment and zero cancelled-worker assignments. An independent
Supabase SQL query confirmed those rows. This is not full approval certification.

Run `41138120065` on `2c0f7b46` passed seven audio scenarios and the native
repository race, but failed LiveKit reconnect generated-answer content. That
FAIL is retained. Subsequent runs retain fixed synthetic output transcripts and
retranscribe this failed WAV for diagnosis; the content criteria are unchanged.
Independent native-action trials now continue after a recorded audio-case FAIL
when the RTC binary was hash-verified and a fresh acceptance token was minted.
The earlier failure still fails the workflow; collecting further evidence does
not waive it.

Native assignments now carry their originating conversation ID in JSON context.
The live staging/cancel/approve/replay controller reads and retires only jobs
with that conversation ID, preventing simultaneous acceptance runs from being
misattributed to one another. State readback is strict: a database error cannot
be mistaken for a successfully cleared pending action. Separate live probes test
the production Pipecat ASGI route with missing/tampered/expired tokens, foreign
org access and membership revocation using a disposable Auth actor. These do
not certify RTC token issuance or fresh authorization at an in-flight tool call.

## Flux partial-word repair and repeated acceptance

The pinned Pipecat 1.12.0 Flux SDK dispatches StartOfTurn and Update text only
through callbacks. The existing Gravitre turn strategy consumes
InterimTranscriptionFrame, so it could not see those words before committed
EndOfTurn. This is the verified protocol gap behind the shared late-classifier
path; the exact contribution of provider timing remains measured, not assumed.
An ordered Flux subclass now forwards those two protocol hooks as interim
frames. The SDK still owns finals and turn commitment. Late updates after
committed EOT are ignored. No cancellation threshold or grace bound changed.

Actual SDK dispatch/strategy regressions cover early cancel from either hook,
non-interrupting backchannels, final-transcript ownership and partial approval
remaining uncommitted. Factory tests patch the new adapter at its import site;
their settings assertions are unchanged. Optional acceptance-only frame and
classification timing sinks retain stage names, timing and character counts,
never interim text. RTC native flush is stamped separately from receiver cutoff.

The live gate schedules three repetitions, retaining every verdict. Each
repetition runs ten matched audio trials (including spoken backchannel) and
four native cancel/approve/replay cases. Native recordings are pinned to run
41141376937 artifact 13019106451 by exact PCM digest; conversation IDs isolate
write readbacks, so resynthesizing input is unnecessary. Every phase receives
a freshly verified short-lived session. One failed trial fails the aggregate;
later passes cannot replace it. Physical playback and human quality review
remain separate requirements.
