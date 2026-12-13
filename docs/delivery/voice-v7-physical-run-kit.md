# Voice V7 physical acceptance: run kit

V7 is the last Voice gate. It is measured on real devices, with live speech providers and a person speaking. This kit is how to run it and score it. A score from this kit is a measurement, not a certificate.

**Approval scope.** The owner approved live, paid provider use for the V7 measurement only. That means no new credentials, no flag changes, and no production or deployment changes. Run it against a non-production deployment of the build under test, not `gravitre.app`.

## What V7 measures

From the Gravitre Voice audit (V7), per device class (iOS Safari and desktop):

| Metric | From → to | Gate | Minimum trials per device |
|---|---|---|---|
| Barge-in stop | You start speaking over the assistant → its audio stops | p95 ≤ 300 ms | 20 |
| First audible | You stop speaking → first meaningful audible assistant speech | p50 ≤ 500 ms | 5 (aim for 20) |
| Plan-only | A plan-only request ends → the plan is audible | p50 ≤ 5 s | 5 |

Percentiles are nearest-rank, and the minimum trial counts are the repository's own (`PERCENTILE_MIN_SAMPLES`). "Meaningful" means content. A chime, breath or filler such as "um" or "let me see" does not count. Place the label at the first content word.

V7 also needs these, recorded in the checklist:
- five consecutive natural Talk exchanges;
- a 20-minute iOS Safari session and a 20-minute desktop session;
- a correction, an approval and a reconnect inside a session;
- acoustic stressors: background noise, overlap, and an accent or code-switch;
- review by someone other than the operator.

## Equipment

- **Devices under test:** an iPhone with Safari, and a desktop browser (Chrome or Safari) with its own speakers. Speakers, not headphones: the gate is what is audible in the room.
- **An independent recorder:** a separate device, never the one under test. It records 16-bit WAV at 16 kHz or more.
  - Best: two channels, with channel 0 a mic close to your mouth (a lavalier or headset mic) and channel 1 a mic about 5 cm from the device speaker. Any two-input USB interface or field recorder works.
  - Fallback: one mic between you and the device, in mono. The draft step then cannot tell who is speaking, so you label more by hand.
- **Audacity** (free), to review and place labels.
- **A quiet room** for the timing trials. Add stressors only in the stressor run.

## Before you start

1. **Deploy the build under test to a non-production host** with live Deepgram Flux and ElevenLabs configured, using the credentials that environment already has.
   - iOS Safari only grants the microphone on HTTPS.
2. **Record the build:** note `git_sha` from the backend `GET /health`. It must be the commit under test.
3. **Record the session:** on desktop, open the browser devtools, Network, WS. Note the `session.ready` frame's `conversation_id` and the provider fields.
   - On iOS, use Safari Web Inspector from a Mac, or note the time instead.
4. **Check the recorder:** start it, clap once in front of both mics, and confirm both channels peak and neither clips.

## Running the trials

Use one recording per device. Keep the recorder running for the whole device run.

- **First audible (R trials).** Ask a short question that needs a real answer, for example "What's the status of the Acme account?". Stop speaking cleanly, and wait for the answer to finish. Do 20 per device.
- **Barge-in (B trials).** Ask for something long, for example "Walk me through this week's open approvals". About 2 seconds into the answer, say "wait, stop" or a correction. Do 20 per device; each needs the assistant audibly talking when you start.
- **Plan-only (P trials).** Ask for a plan without executing it, for example "Plan how you'd follow up on the overdue invoices, but don't do anything". Do 5 per device.

Leave 2 seconds of quiet between trials. If a trial goes wrong (a cough, or the assistant mishears), say "discard" out loud and label nothing for it. Don't relabel it later to make the numbers look better.

## Labelling

1. **Draft:**
   ```
   cd backend
   python scripts/voice_v7_physical.py propose ios.wav --out ios.labels.txt
   ```
   This writes draft speech regions and candidate trial points. Every draft label contains `?`.
2. **Review in Audacity:** open the WAV, then File → Import → Labels with the draft file, and switch the track to spectrogram view.
   - For each trial you keep, move the points onto the waveform and rename them, removing the `?`:
     - `B1 user_onset` / `B1 audible_stop`
     - `R1 user_end` / `R1 first_audible`
     - `P1 request_end` / `P1 plan_audible`
   - Number each kind from 1. Delete the drafts for discarded trials.
   - The `speech` region labels can stay; the scorer ignores them.
3. **Export:** File → Export → Export Labels, to `ios.labels.txt` (likewise `desktop.labels.txt`).

The scorer refuses any label that still has `?`, any trial missing one of its two points, duplicates, and an end before its start. One defect fails the whole file, so a score always covers every trial you kept.

## Checklist

Copy `voice-v7-checklist.template.json` and set each item to `true` only if it happened on these runs. Name the independent reviewer, who must not be the operator, and add notes, for example which stressors were used.

## Score

```
python scripts/voice_v7_physical.py score \
  --run ios-safari:ios.labels.txt --run desktop:desktop.labels.txt \
  --checklist checklist.json --build-sha <git_sha> --operator "<your name>" \
  --out v7-report.json
```

- **Exit codes:** 0 only when every gate passes on both devices and the checklist is complete; 1 when V7 is not met (`blockers` says why); 2 for bad labels.
- **Results per gate:** `PASS`, `FAIL` or `INSUFFICIENT_SAMPLES`.

## What to send back to Voice

- `v7-report.json`.
- Both label files.
- The `/health` `git_sha` and the time.

Keep the WAV recordings private. They contain your voice, so don't post them on the public issue. Voice records the result in the ledger as measured: PASS only if the report says PASS, otherwise NOT MET with its blockers.

## Limits

- Labels are placed by a person, to about 10–20 ms.
- One room, one person and one recorder are one sample of conditions.
- This kit does not measure comparative quality. Blind ratings (V4–V5) are separate.
