# Voice V7 and matched parity: runbook

One protocol, two questions:

1. **V7 interruption and latency on real devices.** Does Gravitre meet the gates on iOS Safari and desktop?
2. **Matched conversational parity.** How does Gravitre compare with ChatGPT Voice, Claude Voice and Grok Voice?

The parity standard is `docs/delivery/voice-parity-standard.md` (on `feat/master-qa-tranche27-orchestration`).

Tools, all under `backend/scripts/`:

| File | Purpose |
|---|---|
| `voice_v7_physical.py` | Draft labels from a recording, score the reviewed labels per assistant and device, side-by-side report |
| `voice_parity_matched_script.json` | The prompts and scenarios every arm runs, in order |
| `voice_parity_run_metadata.example.json` | Metadata recorded for each run |
| `voice_parity_blind.py` | Anonymise clips, collect blind ratings, score per arm |
| `voice_parity_clips.template.csv`, `voice_parity_rating_sheet.template.csv` | Templates for the clip list and the rater sheet |

## Equipment

- **An independent stereo recorder**, not the device under test. A USB interface or field recorder at 16-bit WAV works. Channel 0 is a mic on the person; channel 1 is a mic at the device speaker, 5 to 10 cm away.
- The device under test: an iPhone with Safari, and a desktop browser. Use the same handset and computer for every arm.
- The same room, network and language for every arm. Write the network down (Wi-Fi, speed and round-trip time) in the metadata.
- Each competitor app's current voice mode. Note the product, mode and app version from the app's settings.

## Trial counts (per device class, per arm)

| Metric | Labels | Gate | Minimum trials |
|---|---|---|---|
| Barge-in: person starts speaking → assistant audio stops | `B<k> user_onset`, `B<k> audible_stop` | p95 ≤ 300 ms | 20 |
| First audible: person stops → first meaningful words | `R<k> user_end`, `R<k> first_audible` | p50 ≤ 500 ms | 5 |
| Plan-only: request ends → plan audible | `P<k> request_end`, `P<k> plan_audible` | p50 ≤ 5000 ms | 5 |

- A filler, tone, breath or "one moment" is not `first_audible`. Place the label on the first meaningful word.
- Every arm is scored with the same gates and the same minimums. An arm below the minimum is `INSUFFICIENT_SAMPLES`.

## Order of steps

1. **Freeze the build.** Record the Gravitre git SHA. Record each competitor's app version and the date. Re-record competitor baselines before any release decision.
2. **Record.** For each device class, run the matched script (`voice_parity_matched_script.json`) once per arm, in the same order, with the same speaker. Use one stereo WAV per arm per device, and keep going until the trial minimums are met. Scenarios with no latency label (backchannel, correction, multilingual, reconnect) go on the checklist. An arm that cannot do a scenario is recorded as NOT RUN.
3. **Draft labels.** Run:
   `python scripts/voice_v7_physical.py propose rec.wav --out rec.labels.txt`
   Every draft carries `?`.
4. **Review labels in Audacity.** Import the WAV and the labels, move each point onto the waveform, rename to `B1`, `R1`, `P1` and so on, and remove every `?`. The scorer refuses unreviewed, missing, duplicated or implausible labels.
5. **Write the run metadata.** Copy `voice_parity_run_metadata.example.json` and fill in one entry per labels file: product, mode, app_version, date, device, network and language. A missing field keeps the comparison INCOMPLETE.
6. **Score:**
   ```
   python scripts/voice_v7_physical.py score \
     --run gravitre:ios-safari:g-ios.labels.txt --run gravitre:desktop:g-desk.labels.txt \
     --run chatgpt:ios-safari:c-ios.labels.txt  --run chatgpt:desktop:c-desk.labels.txt \
     --run claude:ios-safari:a-ios.labels.txt   --run claude:desktop:a-desk.labels.txt \
     --run grok:ios-safari:x-ios.labels.txt     --run grok:desktop:x-desk.labels.txt \
     --metadata runs.json --checklist checklist.json \
     --build-sha <sha> --operator "<operator>" \
     --out report.json --markdown parity.md
   ```
   - `DEVICE:LABELS`, with no assistant given, still means a Gravitre run.
   - `v7` is computed from Gravitre runs plus the checklist only.
   - `parity` holds one table per device class and metric, with one column per assistant.
7. **Cut clips for blind rating.** From the recordings, cut one clip per arm per scenario: the assistant's reply plus a short lead-in. Strip anything that names the product, such as wake words, branded tones or self-introductions; if that isn't possible, drop the clip and note it. List the clips in a clips CSV (`voice_parity_clips.template.csv`).
8. **Anonymise:**
   ```
   python scripts/voice_parity_blind.py assign --clips clips.csv \
     --sheet rater-sheet.csv --key private/key.json --copy-to blind-clips/
   ```
   Send raters `rater-sheet.csv` and `blind-clips/` only. The clip IDs are random and the rows are shuffled. `private/key.json` maps each clip to its assistant; it stays with the operator and never goes to raters.
9. **Rate.** At least two raters per arm, independent of the operator. Each rater fills in their own copy of the sheet with naturalness, prosody and listening effort, each 1 to 5, higher is better (5 = effortless to listen to).
10. **Score the ratings:**
    ```
    python scripts/voice_parity_blind.py score --key private/key.json \
      --ratings rater-a.csv --ratings rater-b.csv --out blind-report.json
    ```

## What is never claimed

- **No certification from fixtures.** Synthetic labels, simulator numbers and provider-free tests prove the tooling, not the product.
- **No parity when an arm is NOT RUN, INSUFFICIENT_SAMPLES or INSUFFICIENT_RATERS.** The latency comparison is at best `GRAVITRE_AT_OR_BETTER_ON_ALL_MEASURED`, and only when:
  - every competitor arm is measured on both device classes and all three metrics;
  - the run metadata is complete.

  Even then it covers latency only. Conversational parity also needs the blind ratings (`GRAVITRE_AT_OR_ABOVE_ON_ALL`) and the matched-script checklist.
- **No aggregate averages that hide a failing device, metric or arm.** Each table cell stands on its own.
- **Exact build only.** A report applies only to the SHA and app versions it records.
- **The operator does not review their own run.** The independent reviewer on the checklist must be someone else.

## Privacy

- Recordings, clips, label files, rater sheets and the private key stay private. Do not commit them, attach them to public issues, or upload them to third-party services.
- Publish only the aggregate numbers from `report.json`, `parity.md` and `blind-report.json`, with the build SHA and app versions.
- Do not use competitor voices beyond rating clips recorded for this comparison. No cloning or redistribution.
