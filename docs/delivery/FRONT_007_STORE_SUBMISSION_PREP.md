# FRONT-007.D9 · Store submission prep (App Store and Google Play)

Prepared 2026-12-13 by Front as release owner (founder assignment, `78c685c0f`), from the code on `development` `2b5c53f0e`.

This is preparation only. No App Store Connect, Play Console, TestFlight, signing or Apple entitlement action has been taken, and none is authorized. The accounts must be created by the founder. Every fact below is read from the code and cited. Server-side facts that Front can't see are marked **Core to confirm**. Nothing here is a store-review result.

## 1. App identity

| Field | Value | Source |
|---|---|---|
| Name | Gravitre (QA build: Gravitre QA, never submitted) | `src-tauri/tauri.conf.json`, `tauri.qa.conf.json` |
| Bundle / application ID | `app.gravitre.mobile` (QA `app.gravitre.mobile.qa`) | same |
| Version | `0.1.0`; Android `versionCode` 1000. Build numbers follow the version (decision O5 below) | `tauri.conf.json`; aapt2 on the debug APK |
| Minimum OS | iOS 15.0; Android 8.0 (API 26) | `bundle.iOS.minimumSystemVersion`, `bundle.android.minSdkVersion` |
| Android target / compile SDK | 37 | `gen/android/app/build.gradle.kts` |
| Sign-in link scheme | `gravitre://` (QA `gravitre-qa://`), guarded in CI | `android-manifest-canonical.test.ts` |

## 2. Permissions and their justifications

| Permission | Platform | Why the app needs it | Current wording or note |
|---|---|---|---|
| Microphone (`NSMicrophoneUsageDescription`, `RECORD_AUDIO`) | iOS, Android | Talk records a question only after the user taps. Driving mode (off by default, behind consent) streams the microphone only during an active drive | iOS: "Gravitre uses the microphone when you talk to your agents." Runtime prompt on a device: NOT RUN |
| Face ID (`NSFaceIDUsageDescription`), `USE_BIOMETRIC` / `USE_FINGERPRINT` | iOS, Android | Optional lock before sending an approval | iOS: "Gravitre asks for Face ID before it sends an approval, so only you can approve from this iPhone." |
| `MODIFY_AUDIO_SETTINGS`, `BLUETOOTH` (API ≤ 30) | Android | Driving mode routes audio to the car, a headset or the speaker | Added by the audio-session plugin |
| `INTERNET` | Android | All app data comes from Gravitre's backend | — |
| `ACCESS_LOCAL_NETWORK` | Android, debug builds only | Not used by Gravitre's code. Tauri 2.13.0 declares it only in its Android library's debug source set (`mobile/android/src/debug/AndroidManifest.xml`), so `tauri android dev` can load the frontend from the dev server on the local network under Android 17 (API 37). Its main manifest is empty, so release builds do not inherit it | **Decided (Front), source review only:** keep it, no `tools:node="remove"`. Not declared to the stores. This is not package acceptance: attach the permission inventory (`aapt2 dump permissions`) from the first authorized release APK/AAB. No debug permission is removed, and no signing or submission starts for this check |
| Background audio (iOS `UIBackgroundModes: audio`) | iOS | Not requested. Driving on a locked phone needs it | Waits on decision D6 (founder and security) |

## 3. Data inventory, from the code

**Kept on the device**
- **Session tokens:** in the iOS Keychain or under an Android Keystore key, never in page storage (`lib/secure-store.ts`, `src-tauri/src/lib.rs`).
- **Local preferences** in the web view's storage: theme (`gravitre.theme`), the approval-lock switch (`lib/approval-lock.ts`), and the Driving consent record (`gravitre.driving.consent`). No account content.

**Sent to Gravitre's backend.** Only the build profile's approved origins are allowed, over HTTPS/WSS, enforced by the CSP and the sign-in hardening.
- Sign-in identity, through the web hand-off.
- Workspace content shown in the app: approvals and decisions, assignments, activity, conversations and messages.
- **Talk:** the recorded audio clip, sent for transcription (`api.transcribe`). Text questions and answers go to the conversation. Spoken answers come back as audio (`api.speak`).
- **Driving (off):** a live 16 kHz microphone stream to `/api/voice/pipecat/ws` while a drive is active.

**Not in the app**
- No analytics, advertising, crash-reporting or tracking SDK. Runtime dependencies are React, `@tauri-apps/api`, and the biometric, deep-link and opener plugins (`apps/mobile/package.json`).
- No location, contacts, photos, health or payment data.

**Core to confirm (needed for both privacy forms)**
1. Whether raw audio is kept after transcription, for how long, and whether a third-party speech provider processes it. This is FRONT-007.D2's open "no raw audio kept" item.
2. Retention of transcripts and conversations.
3. Whether any of this data is used to train models.
4. How an account and its data are deleted, and how long that takes.

## 4. Draft privacy answers (to finalize once section 3's Core items are answered)

Answers that depend on O1 (retention and provider practices), O2 (account deletion) or O3 (public disclosure) are **unverified dependencies, not final store answers** (directive 7664610790).

**Apple App Privacy ("nutrition label")**
- **Tracking:** No.
- **Data linked to the user, used for App Functionality:**
  - Contact Info: email, if the account identity is shown or used.
  - User Content: audio data (Talk recordings) and other user content (messages, approvals).
  - Identifiers: user ID.
- **Not collected:** Location, Contacts, Health, Financial, Browsing History, Purchases, Usage Data and Diagnostics. No SDK in the app collects these. **Core to confirm** whether server logs count as diagnostics linked to the user.

**Google Play Data safety**
- **Data shared with third parties:** None from the app. **Core to confirm** for the speech provider: processing on Gravitre's behalf as a service provider is not "sharing" under Play's definition, but this must be stated accurately.
- **Data collected:** personal info (email, user ID); audio (voice or sound recordings); messages (in-app messages). The purpose is App functionality, and collection is required for the account.
- **Encrypted in transit:** Yes (HTTPS/WSS only, enforced in the app).
- **Users can request deletion:** at `gravitre.app/delete-account` (public, no sign-in), linked from the phone's account sheet and the desktop account menu. The request goes by email to `privacy@gravitre.app`. This URL is the Play Data safety deletion link. See O2.

## 5. App review notes (draft)

- **Sign-in:** the app signs in through the Gravitre website (a secure hand-off back to the app). Reviewers need a synthetic **demo account** with sample approvals and assignments. This is the role test-account item.
- **Microphone:** used only after the user taps Talk. Driving mode is off by default and needs explicit consent.
- **Microphone permission is not third-party disclosure or consent.** The OS microphone prompt (section 2) and the Driving consent screen cover recording on the device. Whether a third-party speech provider processes the audio, and what Gravitre discloses or asks consent for, is unverified until O1. The third-party answers above stay drafts until then (directive 7664738108).
- **Face ID:** optional; Approve is gated, Reject and Pause never are.
- **Account creation:** happens on the website, not in the app.

## 6. CarPlay entitlement request (draft text for the founder to submit)

> **Entitlement:** CarPlay voice-based conversation (`com.apple.developer.carplay-voice-based-conversation`).
> **App:** Gravitre (`app.gravitre.mobile`).
> **Use:** Gravitre lets a business owner talk to their AI agents hands-free while driving: ask what needs attention, hear short spoken answers, and pause or continue. CarPlay shows only the templates Apple allows for this category. No message bodies, lists of records or other on-screen content are shown while driving, and approvals are only counted while driving: none can be decided from the car, and they are saved for when the driver is parked.
> **Status:** the native CarPlay scene is not built yet (phase 3). It follows the phone's Driving mode, which is behind a consent gate and off by default.

(Copy stays within the founder's approved car designs. The two copy lines the founder flagged in `FRONT_007_DRIVING_AND_AUTOMOTIVE.md` are still open.)

## 7. Open items before any submission

| # | Item | Owner |
|---|---|---|
| O1 | Section 3's Core items: raw audio retention, speech provider, transcript retention, training use. **Unverified dependency, not a final store answer.** No Core answer recorded; queued with Core behind the M1 patch | Core |
| O2 | **Account deletion: unresolved for both stores** (directives 7664738108, 7665247621). **Sign-up is reachable from the phone's sign-in** (source review at `c2a44f9c6`; not run on a device): the phone opens `{app}/mobile/connect` in the system browser → signed out, its "Sign in" link goes to `/login?next=…` (`apps/web/components/connect/mobile-connect.tsx:109`) → "Get started free" (`apps/web/app/(marketing)/login/page.tsx:404`; also "Sign up here" at `:286`) → `/get-started` creates an account with email and password (`apps/web/app/(marketing)/get-started/page.tsx:160`) or OAuth (`:125`). So both stores' deletion rules apply: [Apple 5.1.1(v)](https://developer.apple.com/help/app-review/guideline-reference/5-1-1-account-deletion) separates manual fulfillment from requiring people to email support; [Google Play](https://support.google.com/googleplay/android-developer/answer/13327111?hl=en) needs an in-app path and a working web route to request deletion. **What exists now (`c2a44f9c6`): an entry point, not verified deletion.** The founder-approved page `gravitre.app/delete-account` (`apps/web/app/(marketing)/delete-account/page.tsx`) still asks people to email `privacy@gravitre.app`; the phone account sheet and desktop account menu link to it. Not deployed. **Decided (founder, 2026-12-13), not built:** a direct deletion-request flow. A signed-in person confirms Delete account in the app or on the web; Core records the request and confirms it; **the founder deletes the account by hand**. A sole admin of a workspace with other members is asked to make someone else an admin first, or the workspace is deleted with the account. Contract proposed to Core in `FRONT_MASTER_PLAN_STATUS.md`, "Interface requests" item 3; Front builds the UI once Core publishes it. **QA test, app links only** (with an authorized QA package): tap "Delete account" on the phone and on desktop; expect the browser to open `{QA app}/delete-account` and the app to stay signed in. This checks the links, not deletion. Unit tests: `apps/mobile/src/__tests__/account-delete-link.test.tsx`, `apps/desktop/src/__tests__/account-delete-link.test.tsx` | Core (request API), Front (UI after Core), founder (fulfillment) |
| O3 | **Privacy policy doesn't mention the microphone or voice recordings.** **Decided (founder, 2026-12-13):** Front drafts a voice and microphone section from Core's O1 answers, for founder or legal review. Nothing is published until the founder approves the final wording. Unverified dependency until then. **Held draft (2026-12-13):** `FRONT_007_PRIVACY_VOICE_DRAFT.md`, from Core's O1 inventory (7665284300). It keeps code paths, derived Voice data, unknown production settings and third-party retention apart, with HOLD lines for every unverified point (provider retention and training, production voice flags, transcript deletion). Not published. Evidence: `apps/web/app/(marketing)/privacy/page.tsx` ("Last updated: April 1, 2026") has no microphone, voice, audio or recording wording | Core (O1 answers), then Front (draft), then founder / legal (approval) |
| O4 | `ACCESS_LOCAL_NETWORK` from Tauri: strip it or justify it | Front. Source review 2026-12-13: debug-only (Tauri's debug source set), nothing to strip. Package acceptance is separate and open: the permission inventory from the first authorized release APK/AAB |
| O5 | **Decided (Front, 2026-12-13):** build numbers follow the app version, with no separate counter. Tauri derives Android `versionCode` = major × 1,000,000 + minor × 1,000 + patch (`tauri-utils` `AndroidConfig.version_code` default), and iOS uses the version. Every store upload bumps at least the patch in `src-tauri/tauri.conf.json`, which keeps both stores' numbers rising. Tauri's `autoIncrementVersionCode` is not used: it needs `tauri.properties` committed and changed on every build. Hard limit: `versionCode` ≤ 2,100,000,000, so major ≤ 2099. No config change | Front (release owner): done |
| O6 | Accounts, signing, TestFlight / Play internal testing, demo account | Founder (manual), then Front |
| O7 | D6 locked-phone decision, before Driving can claim background audio | Founder and security |
| O8 | **Store icons: source and build assets done (Front, `c6e064655`).** Mark from `apps/desktop/src/ui.tsx` (`MARK_BAR`, `#e0f3ec` on `#16a374`). `icons/app-icon-1024.png` (RGB, no alpha, the App Store size), the iOS AppIcon set (alpha stripped), Android mipmaps plus an adaptive icon (`mipmap-anydpi-v26/ic_launcher.xml`, background `#16A374`, foreground inside the safe zone: farthest corner 0.288 of the 0.306 radius). Guarded by `src/__tests__/app-icons.test.ts`. **Still open:** the 512 px Play listing icon and screenshots are uploaded in the consoles at submission (O6), and how the icon looks on a home screen is NOT RUN on a device. The founder may replace the mark with final brand art | Front (done for source); founder (listing upload, brand sign-off) |
