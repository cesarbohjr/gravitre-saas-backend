# Front: human verification checklist (Web and Desktop launch batch)

This answers item 4 of the founder priority update on #638. Each row is a check that only a person or a credential
holder can run. Automated Front evidence (unit tests, fixture journeys, axe, disposable-profile runs) is reported
separately and does **not** count toward any row here.

**Build to review.**
- Web: the `development` commit named in the latest Front report on #638, deployed to a non-production origin by
  its owner. Never production.
- Desktop: the same commit, built with `apps/desktop` → `pnpm tauri build`. QA identity:
  `--config src-tauri/tauri.qa.conf.json`, plus the QA origins. See `FRONT_006_DESKTOP_RUNBOOK.md`.

**What to return.** Post it on #638 under the row number:
- the build commit;
- the OS/browser and version;
- PASS / FAIL / BLOCKED;
- the evidence listed.

No credentials, customer data or real account names in the issue. Use synthetic tenants.

## A. Brand and design approval (founder or design owner)

| # | Check | Where | Evidence to return |
|---|---|---|---|
| A1 | Settings › Clients (partner program): join, add client, held-create note, linked-elsewhere card | Web, desktop width and 375 px phone width, light and dark | 4 screenshots per theme; approve or list changes |
| A2 | Home, Goals, Plays, Approvals, Assignments, Run detail | Web, 1440 / 1280 / 768 / 375 | Screenshot set; approve or list changes |
| A3 | Desktop app: six views, approval detail, reject form, command bar | Installed Desktop, light and dark, at 960 × 640 | Screenshots; approve or list changes |
| A4 | Visual baselines still failing in the fixture suite (`home`, desktop and mobile) | `e2e/front-journey/__screenshots__` and the diff from the latest run | "Replace baseline" or "fix the page": a human decision. Front never replaces baselines on its own |

## B. Screenshot and screen-reader review (accessibility reviewer)

| # | Check | Tool | Evidence to return |
|---|---|---|---|
| B1 | Settings › Clients flow by keyboard only: tab order, visible focus, dialog focus trap and return, the held note announced as an alert | Chrome + NVDA (Windows), or Safari + VoiceOver (macOS) | Short recording or a step log; any announcement that is missing or wrong |
| B2 | Approvals: approve, reject with reason, and the unconfirmed-answer hold announced | Same | Step log |
| B3 | Desktop approval window and tray notifications read correctly | Installed Desktop + NVDA / VoiceOver | Step log |
| B4 | 200% zoom and 320 px reflow on Clients and Approvals | Browser zoom | Screenshots; no horizontal scroll and no lost controls |

### B1 in steps: Settings › Clients, Add a client (NVDA or VoiceOver)

Build: `303875c` or later on `development`, served on a non-production origin with a synthetic MSP owner whose
workspace is already a partner. Use one pairing per run: **Chrome + NVDA** on Windows, or **Safari + VoiceOver**
on macOS. Mouse and trackpad stay untouched. Record the OS, browser, screen reader and their versions, then
PASS / FAIL per step with what was heard. Automated keyboard checks (`e2e/front-journey/msp-clients-keyboard.spec.ts`)
do not count toward any step.

| Step | Do | Expect to hear / see |
|---|---|---|
| B1.1 | Open Settings › Clients. Tab to **Add client** (or **Add your first client**) and press Enter | Dialog announced with its name "Add a client" and its description ("A new workspace you own…"). Focus is inside the dialog, on "Create a client workspace" |
| B1.2 | Tab through the whole dialog twice | Mode choice, Client name, Plan, Your price to the client, Billed, Cancel, Close, then back to the start. Focus never leaves the dialog and is always visible. Create workspace is skipped until a name is typed |
| B1.3 | Press Escape. Then reopen and close with Cancel, then with Close | Each time, focus is announced back on the button that opened the dialog |
| B1.4 | Type a name, then type `abc` as the price | "Enter the price as a number, like 199 or 199.50" is announced **once**. The price field is reported invalid. Create workspace is unavailable |
| B1.5 | Replace the price with `199` | The error is gone, the field is no longer invalid, and its hint reads "In US dollars. Optional, you can set it later." |
| B1.6 | With the server set to refuse the create (a synthetic owner without permission), press Create workspace | While it is sending, focus stays on Create workspace (reported unavailable). Core's reason, ending "Nothing was created.", is announced. Focus is still on Create workspace, and the dialog and the typed name are still there |
| B1.7 | With the create left unanswered (stop the API after the request is sent), press Create workspace | The dialog closes, the held note "We couldn't confirm whether … was created." is announced as an alert, and focus is back on the opener |
| B1.8 | Press Create workspace twice quickly in B1.6 or B1.7 | Only one create request reaches the server (check the API log). There is no automatic retry |

## C. Role-specific authorized accounts and real-user sessions (Integration Lead, with Core)

Runs only once the disposable runner reaches Auth with independent readback. Until then the status is
**BLOCKED — runner** and Front reports it as unverified.

| # | Role | Journey | Evidence to return |
|---|---|---|---|
| C1 | MSP owner (synthetic) | Sign in → Settings › Clients → join → create a client → the client appears; the SQL/API readback shows exactly one workspace | Request IDs, readback output, screenshots |
| C2 | MSP admin | Same page: can add and edit; can't join (owner only) | Screenshots and the 403 text shown |
| C3 | MSP member | Sees "only owners and admins" and no controls | Screenshot |
| C4 | Create with a forced 503 (Core-side fault injection) | Create is held; no second POST; reconciled by hand | Network log showing one POST; the readback |
| C5 | Desktop → "Clients (partners)" link with another workspace selected in the browser | Locked card; zero `/api/msp/*` requests until the explicit switch | Network log |

## D. Signing, notarization and updater (release owner; credentials never on #638)

| # | Check | Evidence to return |
|---|---|---|
| D1 | Windows: Authenticode-signed NSIS installer, timestamped; tamper test fails | `Get-AuthenticodeSignature` output, SHA-256 |
| D2 | macOS: Developer ID-signed, hardened runtime, notarized and stapled; microphone entitlement present | `codesign --verify`, `spctl -a -vvv`, `stapler validate` output, SHA-256 |
| D3 | Updater: version N+1 installed over N keeps the sign-in and settings; rollback to N works | Runbook matrix rows 7–8 |
| D4 | Decide whether to drop the MSI bundle, which can't remove the saved sign-in on uninstall | Decision on #638 |

## E. Installed-app evidence (release owner or QA, per OS)

Fill in matrix rows 3–12 of `FRONT_006_DESKTOP_RUNBOOK.md` on Windows 10, Windows 11, macOS Apple silicon and macOS
Intel. Row 9 covers the new uninstall behaviour:
- Windows: the saved sign-in is gone after uninstall, whichever app-data choice was made.
- Windows: the uninstall confirm page shows the checkbox "Also delete Gravitre settings and cached data" (unticked by default) on one line, not cut off, at 100% and 150% display scaling.
- Windows: app-data folders are kept or deleted as chosen.
- Windows: an update keeps the sign-in.
- macOS: `--remove-saved-credentials` removes the Keychain item.

## F. Phone devices, native storage and in-car audio (release owner or QA, with device permission; directive 7656807815 item 4)

Native evidence only. The browser-tier lifecycle harness (5 cases on `82e91a59`, jsdom, simulated restart) does **not** count toward any row here. Automotive dashboards and CarPlay/Android Auto entitlements stay in `FRONT_007_DRIVING_AND_AUTOMOTIVE.md`; this section covers only phone evidence and in-car audio heard through a real vehicle or head unit.

| # | Check | Needs | Evidence to return |
|---|---|---|---|
| F1 | `pnpm qa:native-lifecycle -- --platform ios` runs the five lifecycle cases on a simulator or device, the interrupted/expired sign-in included | macOS host with Xcode and `simctl`, `src-tauri/gen/apple`, a native driver implementing the harness host (with `advanceClock`) | The runner's JSON report (statuses and counts only, no tokens) and the build commit |
| F2 | Same for `--platform android` | Android SDK, NDK, `adb`, emulator with `/dev/kvm`, the tracked Android project, a native driver | Same |
| F3 | iOS Keychain: the session is stored, survives relaunch, and is removed on sign-out | iOS device or simulator, QA build | Step log; Keychain item present/absent at each step (no values) |
| F4 | Android Keystore-backed storage: same as F3 | Android device or emulator; Front's Keystore implementation (needs the Android SDK) | Same |
| F5 | Cold deep link: the `gravitre-qa://auth` link opens the app from a killed state and redeems once. Also `gravitre-qa://open?view=appr&select=<id>`: from a killed state and while running it opens that approval's detail without deciding anything, and a link with another workspace's `org` asks before switching (`51b40e03`, local tests only). Expired session (directive 7660886505; fixture evidence `60eeb159`, `open-link.test.tsx` and desktop `open-links.test.tsx`), synthetic accounts only: (a) phone: let Core end account A's session, open an approval link, sign back in as A, and the item opens only after A is confirmed, through the same workspace question and with no decision sent; (b) phone: the same, but sign in as account B, and nothing from the link opens or is queued, even if B is in that workspace; (c) desktop: a link waiting when the session ends is dropped, so after signing back in the person opens the link again. Explicit sign-out drops waiting links on both | Device or simulator; two synthetic accounts | Step log; Core log showing one redemption, no decision request from the open link, and no read of the linked item for account B |
| F6 | Microphone: permission prompt wording, denial path, and Talk working once allowed | Device with a microphone (`RECORD_AUDIO` on Android, `NSMicrophoneUsageDescription` on iOS) | Screenshots of the prompt and the denied state; a short recording note |
| F7 | In-car audio: Driving mode speech heard through the vehicle (Bluetooth or CarPlay/Android Auto audio), interruption by a call or navigation prompt, and resume. Uses Front's audio-session plugin (`4940b7b9a`); first compile it on a Mac (`tauri ios build`) and with the Android SDK. Check: no listening before the session is held; a call, Siri, a navigation prompt and switching the car off each pause and release the car's audio; nothing resumes until Resume; no earlier audio is sent after Resume; ending the drive gives the car's audio back. Non-sensitive test speech only, existing device owner only | A vehicle or head unit; for CarPlay, Apple's entitlement (FRONT-007.C1) | Step log per vehicle/head unit and OS version; no recordings of real people |

### F6 on a device: prerequisite evidence and steps (directive 7660296141)

**Prerequisite, provider-free only (does not pass F6).** Both commits are in `apps/mobile/src/__tests__/voice.test.tsx` (jsdom, fake microphone stream, no provider):

| Case | Test | Commit / tree | Result |
|---|---|---|---|
| Refused, then allowed: no Listening, no recorder, nothing sent; a later allowed tap listens | "a blocked microphone says how to allow it, records and sends nothing, and a later allowed tap listens" | `e9c57435` / `16762bbd` | 18/18 Talk tests, 257 phone tests |
| Active microphone taken away mid-recording: leaves Listening, discards unsent audio, recoverable message; an older track ending can't stop a newer capture | "the microphone taken away mid-recording: …" | `e9c57435` / `16762bbd` | same; 3 mutations fail it |
| Permission granted late, after leaving Talk or switching workspace: the stream is stopped at once, no recorder, no Listening, nothing sent; still-current control listens | "permission that arrives after leaving Talk or switching workspace …" and "permission that arrives while Talk is still current starts listening" | `090b1c62` / `d690daac` | 20/20 Talk tests, 259 phone tests; 3 mutations fail it |
| Discarded capture A's late recorder events while capture B records: A can't stop B's microphone, add samples to B, or cause an upload; B then sends only its own audio (directive 7660666807) | "late recorder events from a discarded capture can't stop, feed or send a newer capture" | `58ff6ebe` / `7d9795be` | 21/21 Talk tests, 260 phone tests; 2 mutations fail it (before the fix: B's mic stopped, 8000 bytes sent instead of 5000) |

**Device steps for F6 (iOS and Android each).** Record the build commit, OS version and device model. For every step, note three things: what the app shows, whether the **OS microphone indicator** (iOS orange dot / Control Center; Android green privacy chip) is on, and whether any audio upload happened (Core or proxy log: no transcription request).

1. First prompt: wording matches `NSMicrophoneUsageDescription` / the Android `RECORD_AUDIO` rationale. Deny it: the blocked message shows, no Listening, indicator off, no upload.
2. Allow it in OS settings, return, tap Talk: Listening, indicator on; tap Send and one transcription is made.
3. **Late grant after leaving** (keep separate from step 4): tap Talk so the OS prompt shows, leave Talk (or switch workspace, or background the app), then allow. Expect: no Listening when you return, indicator goes off promptly, no upload.
4. **Active revocation** (keep separate from step 3): while Listening, revoke the microphone (iOS: Settings › Privacy › Microphone; Android: the privacy chip or app permissions). Expect: Talk leaves Listening with "The microphone stopped, so nothing was sent.", indicator off, no upload; tapping Talk again asks again or shows the blocked message.
5. **Discarded capture, then a new one** (keep separate from steps 3 and 4; use non-sensitive test audio, e.g. reading a fixed phrase, in an approved setup): tap Talk and speak phrase A, send the app to the background before tapping Send, return, tap Talk and speak a different phrase B, then tap Send. Expect: when backgrounded, A's indicator goes off; on return B's indicator comes on and **stays on** while B records (A must not turn it off); exactly one transcription request is made, after Send, and the transcript shows only phrase B. Note the indicator state at each step and the number of transcription requests.

Return the screenshots and per-step notes above. Steps 1–5 are for the existing device owner only (release owner or QA with device permission); Front does not run them. iOS and Android stay **NOT RUN** until that owner returns them.

**Status today.** Every row in A–F is NOT RUN. Front will mark a row passed only when a reviewer returns the evidence
above for the named build.

## G. M2: signed-in Goal and approval journey with a screen reader

Added 2026-12-27 for M2-16b. **Owner: Front.** A person runs this with a real screen reader. If no machine, tester or address is available the row stays **BLOCKED**; it is not passed or waived. Automated checks and simulated screen readers do not count.

**Pairings (owner decision, 2026-12-28).** The first pilot needs **both**: NVDA 2025.x with Chrome on Windows 11, and VoiceOver with Safari on macOS 15 or later. Either may be run first. A pass on one is not a pass on the other, and a desktop pass is not a phone pass.

**Moved to broader launch validation, both NOT RUN:** VoiceOver with Safari on iPhone, and NVDA with Firefox ESR. They are not passed and not dropped. The scope and the commitments checked are in [`PRIVATE_PILOT_CHECKLIST.md`](PRIVATE_PILOT_CHECKLIST.md#3-screen-readers).

**Build.** The exact M2 candidate named in `m1-gap-ledger.md`, on the tester's own computer, with synthetic people and data. No hosting and no new accounts. From a clean checkout of that commit:

```
bash scripts/ci/m2/hands-on.sh <full commit>
```

It starts the same local stack as the CI journeys, prints where the sign-ins and addresses are, and stays open until the tester presses Enter. Then it saves what the system recorded. That file is not the screen-reader result.

- **Windows 11:** run it in Ubuntu in WSL 2, and use Chrome and NVDA in Windows at `http://localhost:3000`.
- **Mac:** the setup needs Linux on Intel or AMD, so it does not run directly on a Mac. Run it on a Linux or Windows computer, then on the Mac open `ssh -N -L 3000:localhost:3000 <that computer>` and use Safari at `http://localhost:3000`.
- Neither has been tried on a tester's computer yet.
- **Is plain HTTP enough? For G1 to G7, yes.** Nothing in the pass rule or the Master Plan asks for HTTPS here, and no step uses the microphone, the one feature that would need it. The older matrix asked for a hosted workspace; the owner replaced that with this local setup on 2026-12-28. Safari has not been tried against it. If sign-in fails there, stop and record the row as BLOCKED. Voice on a device and the signed Desktop app do need HTTPS addresses, and none exist.
- **It runs the development server.** Its floating developer button can be read out. It is not part of the product, so note it but don't count it.
- **Starting and stopping.** Setting up needs the internet and takes about ten minutes. The database listens on this computer only; the script stops if it does not. The sheet with the test sign-ins is deleted at the end.

**Rehearsal (2026-12-28, not a result).** A script went through G1 to G7 in Chromium on Linux, by mouse, without a screen reader. The setup works and the system recorded A rejected, B run once and confirmed, the approver removed and C still waiting. It found that Settings, Team listed only the signed-in person, so G7 could not be done. That is fixed. It says nothing about what a tester will hear. The current build, `0d95fd0a9d2b8c1859db04ab740bab5c32cb9f27`, was then started once with this script on the same day: it reached the point where the tester takes over, and the database listened on that computer only. The steps were not repeated on it.

**People and data.** One synthetic workspace. One person starts the Goal and also owns the workspace, so they remove the approver in G7. The other is the approver. **Three separate waiting decisions**, so no step uses up another's:

| Decision | Used in | What happens to it |
|---|---|---|
| A | G4 | Rejected with a reason |
| B | G5, G6 | Approved once, runs, and its result is read back |
| C | G7 | Left waiting. The workspace owner removes the approver, and the approver then tries to approve it. It must stay waiting |

Use the keyboard only. For every step write down where the focus was before and after, and the words actually heard, not the words expected.

| Step | Do | Expect to hear |
|---|---|---|
| G1 | Sign in as the person who starts the Goal and open the Goal | The page title, the Goal's name and its state |
| G2 | Read the plan options and the evidence for them, then start the Goal | Each option and its evidence, the start control's name, and that the run now waits for an approver |
| G3 | Sign in as the approver and find the waiting decision | That this decision is yours to make, what it will change, and both controls by name. The shared list says "Pending decisions" |
| G4 | Reject decision A with a reason, on the Approvals page. The run page asks for one too | The reason field's label, the result, and focus landing somewhere sensible |
| G5 | Approve decision B, once | The result announced once, and "decision recorded" not read as "finished" |
| G6 | Return to the Goal after decision B's run ends | That the run finished and its result is not verified yet. The Ledger says "Run finished. Not verified yet." Note whether it makes sense when heard |
| G7 | With decision C still waiting and open in the approver's window, the workspace owner removes the approver in Settings, Team members: Edit, Remove from team, Remove member. The approver then tries to approve C | "You no longer have access to this workspace. Nothing was done." The page may say so by itself within seconds, with the Approve button gone; that also counts. Focus should be on that message |

**Session record, one per pairing**

| Step | Focus before | Focus after | Words heard | Done by keyboard | Pass or fail |
|---|---|---|---|---|---|
| G1 | | | | | |
| G2 | | | | | |
| G3 | | | | | |
| G4 (A) | | | | | |
| G5 (B) | | | | | |
| G6 (B) | | | | | |
| G7 (C) | | | | | |

Pass: every step completes by keyboard, every control has a name, role and state, every state change is announced, and focus is never lost.

| Pairing | Tester | OS and version | Browser and screen reader versions | Build | Result |
|---|---|---|---|---|---|
| NVDA with Chrome, Windows | none named | | | | **BLOCKED**: Front has not named a tester or a Windows 11 PC |
| VoiceOver with Safari, macOS | none named | | | | **BLOCKED**: Front has not named a tester or a Mac |
| VoiceOver with Safari, iPhone (broader launch) | | | | | **NOT RUN** |
| NVDA with Firefox ESR, Windows (broader launch) | | | | | **NOT RUN** |
