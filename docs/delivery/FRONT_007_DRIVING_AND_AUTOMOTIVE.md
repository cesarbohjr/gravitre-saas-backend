# FRONT-007: Driving Voice Mode, vehicle audio, CarPlay and Android Auto

Recorded 2026-12-10 by Front engineering, from the multi-agent directive "Mobile Launch, Driving Voice Mode, Apple CarPlay & Android Auto".

This file registers the directive's mobile and automotive requirements as **sub-requirements of FRONT-007**. It is not a separate plan or checklist. The authoritative checklist is the Master Plan Command Centre, which Algo reconciles with `FRONT_MASTER_PLAN_STATUS.md`. The 12 QA gates and E01–E24 traceability are unchanged. Nothing here is certified, released or deployed.

Launch order is unchanged:
1. Commercial launch: Core, Nexus, Voice, web, desktop.
2. FRONT-007 mobile release, with Driving Voice Mode.
3. Dashboard integration (CarPlay, Android Auto), only where eligible.

Dashboard work does not block phases 1 or 2.

## Sub-requirements

Statuses use the Master Plan's four values. "Front" is Claude Front.

| ID | Requirement (directive §10 unless noted) | Today, with evidence | Status | Owner → dependencies |
|---|---|---|---|---|
| FRONT-007.D1 | Voice-only conversations, with no typing or screen interaction during an active drive | The phone's Talk is tap to record, tap to send (`apps/mobile/src/screens/Voice.tsx`, slice 7, `77d29ed71`). It needs taps every turn, so it does not meet this requirement. Voice's hands-free contract is published (`FRONT_007_DRIVING_VOICE_CONTRACT.md`). Behind the gate, Front has built the parts of a drive that needs no taps: microphone frames and reply playback in the contract's shape (`apps/mobile/src/lib/pcm.ts`, `dd2490f1c`); a native WebSocket that sends the bearer token in a header, never in the URL (`src-tauri/src/voice_socket.rs` and `lib/native-socket.ts`, `d0bb5cf3a`); and the run that combines them with the audio session (`lib/driving-run.ts`, `8645440d8`). The microphone opens only once audio is held and the drive is listening. It is released on any pause and at the end. Fixture tests only: no device, native audio or live socket has run it, and nothing in the app starts a drive. | **In Progress** | Front: a Driving mode screen that starts listening on open and needs no taps. → Voice: hands-free turn-taking (end-of-speech detection, barge-in) from the existing engine, with a mobile contract. Front won't build a second engine (§4). |
| FRONT-007.D2 | Conversations save automatically to authenticated history | Talk's first turn creates a conversation through Core, and later turns continue it (`createConversation`, `chat` with `conversationId`). The phone sends no surface until Core's `"mobile"` origin (`5a254420d`) is applied and released. | **In Progress** | Front (client done). → Core: confirm every spoken turn persists, user and assistant, with no raw audio kept (§5). → Agent 4 verifies. |
| FRONT-007.D3 | Resume earlier conversations across phone, web and desktop | Ask lists and opens conversations from any surface (slice 6, `104fb83de`). Desktop labels phone conversations (`8ab6055f6`). Talk can now continue an Ask conversation: "Continue by talking" on an open conversation reads its messages, sends the first spoken turn with that conversation's id and its last 20 messages, and creates no new conversation (`82d3444c0`). If the conversation can't be read, Talk says so and starts a new one. The hand-off is dropped on a workspace switch. Still by tap, not hands-free, and not by voice command. | **In Progress** | Front: "continue my last conversation" by voice in Driving mode, after Voice's hands-free contract (D1). → Nexus: concise spoken recap of the resumed context (§6). |
| FRONT-007.D4 | Reliable vehicle audio routing: Bluetooth hands-free and CarPlay/Android Auto audio | Recording uses the web view's `MediaRecorder`. 2026-12-12, `4940b7b9a`, behind the gate: Front's native plugin `src-tauri/plugins/audio-session`. On iOS, `playAndRecord`, `voiceChat`, Bluetooth HFP and loudspeaker fallback, released with `notifyOthersOnDeactivation`. On Android, voice-communication focus and routing to the car, a Bluetooth or wired headset, or the speaker. The session is held only while a drive is active. The page side (`lib/audio-session.ts`, `audio-session.test.ts` 16) and the Rust crate are tested here. 2026-12-13: the Kotlin plugin compiles (`compileDebugKotlin`, no errors or warnings) against the `tauri` 2.13.0 Android library, with Android platform 34/36, AGP 8.11.1 and Kotlin 2.0.21, in a scratch Gradle project. This only shows the code builds: it has not run on any phone. The Swift code is still not compiled: that needs Xcode. | **In Progress** | Front: compile the Swift code on a Mac. → Release owner: real iPhone and Android phones and a car or head unit (§3). |
| FRONT-007.D5 | Interruptions, reconnection, route changes | Going to the background drops the recording and stops playback, on purpose (privacy, slice 7). 2026-12-12, `4940b7b9a`, behind the gate: the plugin reports calls, Siri or a muted microphone, navigation prompts (Android audio focus), a lost route and audio-service resets. Each of these pauses the drive and releases the session. Nothing resumes by itself, audio captured while paused is never sent later, and callbacks from an ended drive are ignored. Fixture tests only. The Kotlin side compiles (see D4); the Swift side is not compiled and nothing has run on a device. | **In Progress** | Front: Swift compile and device runs (checklist F7). → Voice: session recovery after network loss (§4). |
| FRONT-007.D6 | Works with the phone locked | Two blockers. (a) Talk stops when the app leaves the foreground. (b) The iOS sign-in is stored with the `keyring` crate's default Keychain accessibility. No `kSecAttrAccessible` is set, so Apple's default, readable only while unlocked, applies, and a launch or refresh while locked can't read it. Apple: "CarPlay is frequently used while iPhone is in a locked state" (CarPlay Developer Guide, Oct 2026, p. 30). | **Blocked** | **Decision needed (founder and security):** both fixes loosen a current control. (a) An audio background mode while Driving mode is on. (b) Keychain `AfterFirstUnlockThisDeviceOnly` for the session entry. Front won't change either without approval ("do not weaken security controls"). → Agent 4 reviews. **Founder decision 2026-12-13: hold both.** Revisit when Driving and CarPlay are closer to shipping. |
| FRONT-007.D7 | Microphone permission and privacy controls | iOS `NSMicrophoneUsageDescription` is set. Android `RECORD_AUDIO` is in the tracked manifest (`ae01208ab`) and in both identities' debug APKs (aapt2, 2026-12-13, `FRONT_007_QUALIFICATION.md`). Runtime prompt on a device: NOT RUN. Store privacy answers drafted from the code in `FRONT_007_STORE_SUBMISSION_PREP.md`. | **In Progress** | Front: done for the client; device prompt with the native run. → Core: retention and deletion controls for driving conversations (§5; prep doc §3). → Founder: the privacy policy doesn't mention voice recordings (prep doc O3). |
| FRONT-007.D8 | Real-device testing: voice, persistence, lock, interruptions, vehicle audio | Phone checks run in WebKit and Chromium only (`phone.spec.ts`; 12 passed at `cbd0f11f1`). No device, simulator or car here. | **Blocked** | Release owner: devices and vehicle. → Agent 4: independent evidence (§7). |
| FRONT-007.D9 | Store review: App Store and Google Play | No signing, TestFlight or Play Console action is authorized. 2026-12-13: submission prep drafted from the code (`FRONT_007_STORE_SUBMISSION_PREP.md`): identity, permission justifications, data inventory, draft Apple and Play privacy answers, review notes, CarPlay request text and open items O1 to O7. Nothing submitted. | **In Progress** (prep only) | Front (release owner): O4, O5. → Founder: accounts, signing, demo account, account deletion path (O2), privacy policy (O3). → Core: audio and transcript retention (O1). |
| FRONT-007.D10 | Founder review before significant design changes | Driving mode screens (listening, answering, paused and saved; iOS and Android, light and dark) were sent to the founder on 2026-12-10 in the design mock (`apps/mobile/design/phone-mock.html`, `d3e599231`). On 2026-12-10 the founder sent the native iOS and Android design to follow (`apps/mobile/design/phone-native-mock.html`), including Driving listening, answering and paused. The phone is being built to it in slices; Driving mode's screens come last, and its behaviour still waits for D1. On the same day the founder sent the CarPlay (C1 to C4) and Android Auto (A1 to A5) designs, added to the same mock. | **In Progress** | Front: build to the founder's design. |
| FRONT-007.C1 | CarPlay dashboard (phase 3) | Eligible category exists. See "Apple CarPlay" below. The founder's CarPlay design arrived on 2026-12-10 (C1 to C4, light and dark, in `apps/mobile/design/phone-native-mock.html`) and uses only templates Apple allows for this category. See "Car designs from the founder" below. | **Not Started** (phase 3) | Front: native CarPlay scene to this design, after D1, D4, D5 and D6. → Release owner: entitlement request to Apple. → Founder: go/no-go, and the two copy lines flagged below. |
| FRONT-007.A1 | Android Auto dashboard (phase 3) | No supported category fits a conversational assistant. See "Android Auto" below. The founder's Android Auto design arrived on 2026-12-10 (A1 to A5) and is kept ready, but it can't be listed under any current category without misclassifying Gravitre. | **Blocked** (no eligible category) | Front records the limitation and keeps the design; the phone's Driving mode over Bluetooth stays the Android path. Re-check Google's category list each quarter; if a conversational category appears, build to this design. |

### Requirements the directive implies but doesn't state

These are added as acceptance details of the rows above, not as new items:
- **Driving safety copy (D1, C1):** spoken prompts never ask the driver to pick up the phone. CarPlay forbids this outright (guideline 2 for all apps). The same rule applies to phone-only Driving mode.
- **No visual answer text while driving (D1, C1):** CarPlay voice apps must not "show text or imagery in response to queries". Driving mode shows state only (listening, thinking, speaking) and keeps the transcript for later in Ask.
- **Approvals by voice (D1):** Talk approves nothing today. Driving mode keeps that: a pending approval is spoken as waiting and is handled later, so no consequential action is taken by voice while driving. Any change would need Core, Nexus and an explicit decision.
- **Uncertain sends (D5):** the "may have reached Gravitre, never resent" rule from Ask and Talk carries over to reconnection.
- **Session audio only while active (D4, C1):** CarPlay requires the audio session to be held only while voice is in use. The phone mode should behave the same way so it doesn't hold the car's audio.

## Apple CarPlay (C1): eligible in principle

Source: Apple, *CarPlay Developer Guide*, October 2026. Downloaded 2026-12-10 from `developer.apple.com/download/files/CarPlay-Developer-Guide.pdf`, sha256 `e2c7d1a068de89f6f540f5f19312bd27dc8ddc8eed7c1d514d912a80042c093d`. Also `developer.apple.com/carplay/`, which lists "voice-based conversational apps" among the categories.

- **Category:** "Voice-based conversational apps enable conversations with voice assistants." (p. 4)
- **Entitlement:** `com.apple.developer.carplay-voice-based-conversation`, minimum iOS 26.4 (p. 14). It can't be combined with another CarPlay entitlement in the same app (p. 14), and "Multiple categories cannot be combined in a single app" (p. 4).
- **Category rules (p. 8):**
  1. The app "must have a primary modality of voice upon launch; and after launch, appropriately respond to questions or requests and perform actions."
  2. "Only hold an audio session open when voice features are actively being used."
  3. "Optimize for voice interaction in the driving environment (for example, don't show text or imagery in response to queries)."
- **Rules for all CarPlay apps (p. 5):**
  - The app must be designed primarily for its category.
  - It must never tell people to pick up their iPhone.
  - "All CarPlay flows must be possible without interacting with iPhone."
  - No unrelated features.
  - "Never show the content of messages, texts, or emails."
- **Templates (p. 15):**
  - Allowed: action sheet, alert, grid, list, tab bar, information and point of interest.
  - Voice control is allowed from iOS 26.4.
  - Depth is limited to 3 templates, including the root.
- **Recording (p. 30):** generally not supported in CarPlay. The exception is navigation and voice-based conversational apps, which may record "only in conjunction with the voice control template".
- **Locked phone (p. 30):** items with `kSecAttrAccessibleWhenUnlocked` and similar classes can't be read while locked. This is why D6 is a prerequisite.

**What Gravitre would need:**
- Apple's approval of the entitlement, requested by the account holder.
- A native CarPlay scene using the voice control template, built on the same Voice engine (D1).
- D4, D5 and D6 done first.

Gravitre's purpose, conversations with a business assistant, matches the category's definition. That is Front's reading, not an Apple decision; Apple reviews each request. Until it is granted, no dashboard availability is promised, and installing the phone app does not put Gravitre on a CarPlay screen.

## Android Auto (A1): no eligible category today

Sources, read 2026-12-10:
- `developer.android.com/training/cars` (supported categories)
- `developer.android.com/training/cars/apps`
- `developer.android.com/training/cars/distribute`
- `developer.android.com/docs/quality-guidelines/car-app-quality` (read in part)

- **Supported categories, as Google lists them:**
  - Media (audio)
  - Communication: messaging notifications; templated messaging (labs); calling (labs)
  - Navigation
  - Point of interest
  - IoT
  - Weather
  - Parked: video, games, browsers (labs)

  None is for voice assistants or conversational AI.
- **Gravitre doesn't fit the existing categories:**
  - Media apps browse and play audio content.
  - Messaging must be "a peer-to-peer messaging service and not notification services" (MF-5), and long-form messaging is not permitted (MF-4).
  - "The app must not include features outside the app types intended for cars" (PC-1).

  Classifying Gravitre as media or messaging to get onto the dashboard would misrepresent it, and the directive forbids that (§8).
- **Listing:** listing on Android Auto is separate from ordinary Play review. It needs:
  - a Play Console form-factor opt-in;
  - a supported category;
  - an extra manual car-app quality review, blocking for open testing and production.

**Result:** Android Auto dashboard support is not possible under Google's current categories. The Android path is the phone's Driving mode over the car's Bluetooth or projected audio (D4), which still has to be tested in a car. Re-check Google's category list each quarter. If a conversational category appears, A1 reopens.

## Car designs from the founder (2026-12-10)

The founder sent the dashboard designs on 2026-12-10. They are in `apps/mobile/design/phone-native-mock.html` (car section), 800×480, light and dark.

**CarPlay (C1), checked against Apple's CarPlay Developer Guide (October 2026):**

| Screen | Template | Check |
|---|---|---|
| C1 Listening (root) | Voice control (iOS 26.4+) | Allowed. Recording only with this template, as the guide requires. Shows state only, no answer text. "End" releases the audio session. |
| C2 Answering | Voice control | Allowed. State only ("Say “stop” to interrupt"); the spoken answer is not shown as text. |
| C3 Recent | List, pushed from the root | Allowed. Depth 2 of the 3 allowed. Rows show conversation titles and status, not message content. |
| C4 Paused for a call | Alert | Allowed. Resume or End; the conversation is saved in Ask. |

Flagged for the founder (copy, not layout): Apple says an app must "never tell people to pick up their iPhone". **Decided by the founder on 2026-12-10: use "Saved for when you're parked", the Android Auto A5 wording.** Changed in the design mock (`apps/mobile/design/phone-native-mock.html`):
- C3, approvals row: "Review them on your phone when you're parked" → "Saved for when you're parked".
- C1, Listening: "Ask about your work. Approvals stay on your phone." → "Ask about your work. Approvals are saved for when you're parked."

The CarPlay scene is not built yet (phase 3), so no app code changed. Android Auto A1, Listening, was then changed the same way on the founder's answer later on 2026-12-10: "Ask about your work. Approvals stay on your phone." → "Ask about your work. Approvals are saved for when you're parked." The Android Auto scene is not built yet either, so again only the design mock changed. The founder then approved the same change for the Android Auto home list's approvals row (A3): "3 approvals wait on your phone" / "Review when you're parked" → "3 approvals" / "Saved for when you're parked", matching CarPlay C3. Only the design mock changed. The approvals row must not open anything on the car screen, since approvals are not decided while driving (see "Product rules" above).

**Android Auto (A1):** the design uses Car App Library templates: list (A1 home), message (A2 to A4 listening, answering, paused) and pane (A5 assignment). It is kept ready. It can't ship today: Google's categories have no place for a voice assistant (see "Android Auto" above), and listing it as messaging or media would misclassify Gravitre (§8). Until a category exists, Android drivers use the phone's Driving mode over the car's audio (D4).

**Car screens as data (2026-12-10, `apps/mobile/src/lib/car-scenes.ts`):** the CarPlay and Android Auto screens above are now plain data built from the Driving state mapping (Voice contract `ff730e314`). A native CarPlay or Android Auto scene would render them. Neither native scene exists, nothing in the app uses this file, and C1 and A1 keep their statuses: phase 3, and Blocked for Android Auto. Native code can't be built or tested here: there is no Xcode or simulator, and the Android SDK host is blocked. What the data keeps:
- state only;
- never a conversation preview, result, error or summary;
- the approvals row opens nothing;
- "saved in Ask" only when Core confirmed it;
- no copy asks the driver to pick up, unlock or read the phone.

Design-fidelity questions, **all four accepted by the founder on 2026-12-10** ("yes that's ok"):
1. **CarPlay title and subtitle:** CarPlay's voice control state takes title variants, not a title and a subtitle, so C1's second line ("Ask about your work. Approvals are saved for when you're parked.") may show only as a longer variant of "Listening". This needs checking on a CarPlay simulator.
2. **CarPlay "thinking" line:** the mock's thinking line "Checking HubSpot and Gmail" needs tool names that Voice's contract doesn't send, so thinking shows "Working on it" / "Say “stop” to interrupt".
3. **CarPlay C3 header "On your phone":** this is the approvals section's header in C3. It doesn't tell the driver to do anything, but it names the phone; keep it or rename it.
4. **Android Auto A5 "Continue by voice":** Core gives no conversation tied to an assignment, so the pane shows status only and has no actions.

What changed after the founder's answer:
- **Question 1:** accepted as is. If the CarPlay simulator shows only one line, the second line becomes a longer title variant. Still to be checked on a simulator.
- **Question 2:** the mock's CarPlay thinking line now reads "Say “stop” to interrupt".
- **Question 3:** "On your phone" stays.
- **Question 4:** the mock's A5 no longer has the "Continue by voice" button.

**Shared with the phone's Driving mode:** the same states (listening, answering, paused for a call, ended), and the same rule that approvals are spoken as waiting and decided later. These states come from the Voice engine's hands-free contract (D1), which Front does not build.

## Front client for Voice's contract (2026-12-10)

`apps/mobile/src/lib/driving-session.ts` is the phone's side of the "Open, converse, close" section of Voice's contract (`ff730e314`). It sits behind the gate: nothing in the app imports it, and it doesn't start the microphone or play audio itself. It is tested against a fake socket only.
- It waits for `session.ready` and the phone's readiness. Only then does it send 16 kHz mono PCM16 `audio` frames, and nothing else: no text, no end-of-speech packet, no approval, no retry.
- It passes reply audio on for playback, and drops audio for a reply that was cut, with or without a `reply_id`. A pause or an end flushes playback.
- End closes the socket with 1000. Every socket is a generation, and late frames or closes from an older one are ignored.
- Reconnect resumes only a conversation the server named in `session.ready`, never one it guessed, and never after the person ended or the server refused.

**Open question for Voice and Core (transport):** the contract sends the bearer token in an Authorization header, and a web view's WebSocket can't set headers. The server also accepts `access_token` in the query, which is what the web client uses. Front has not used that on the phone, because a token in a URL can end up in proxy and server logs. The phone needs either a native WebSocket transport that can send the header, or an agreed alternative from Voice and Core. Until then the client takes its transport from outside (`open(url, headers, handlers)`), and activation stays blocked anyway.

**Answered on the Front side (`d0bb5cf3a`):** the phone now has a native WebSocket (`voice_socket_open` in `apps/mobile/src-tauri/src/voice_socket.rs`). It sends the token only in the Authorization header and refuses any URL with a token in its query, userinfo or fragment. It accepts only `wss` on `/api/voice/pipecat/ws` to the one Voice origin approved for the app's identity and build. The production app (`app.gravitre.mobile`) may open only `gravitre-saas-backend-production.up.railway.app`, the production API in `PRODUCTION_PROFILE`. The QA app (`app.gravitre.mobile.qa`) may open only the QA API origin it was built with (`VITE_GRAVITRE_QA_API_BASE`, never a production origin). Any other identity may open nothing. The page checks the same origin before handing the token over. No wildcard is accepted, and an unsupported destination gets no connection and no credential (pinned in `6d1cfa2ed` after review 7661598250; the first version accepted any `*.up.railway.app`). `ws://localhost` is allowed in debug builds only. A local Rust test checks that the header arrives and the URI carries no token. Voice and Core don't need to change anything. It has not run against the live server or on a device.

## Order of Front work (without delaying phase 1)

1. D10: a Driving mode design shown to the founder as screenshots, built from the phone's existing styles.
2. D1 and D3 client work behind the Voice agent's hands-free contract. Front stubs the contract in tests only; nothing ships until Voice publishes it.
3. D4 and D5 native audio-session plugin, then device tests by the release owner.
4. D6 after the founder and security decision.
5. C1 only after phase 2 and Apple's entitlement.
