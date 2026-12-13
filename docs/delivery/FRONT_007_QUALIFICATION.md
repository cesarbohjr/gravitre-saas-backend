# FRONT-007 phone app: journey and distribution qualification

Directive [7644610333](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638#issuecomment-7644610333): after the secure handoff and lifecycle evidence, qualify the existing customer and Voice journeys and distribution preparation against the original FRONT-007 criteria. Browser fixtures do not stand in for native iOS/Android evidence or store acceptance.

Commit qualified: `d83fcebf51b087b6e5110da6d676ca8f11ef37a8` (`development`, 2026-12-12).

**Tiers used below**
- **U**: vitest in jsdom, real components, Core answered by fixtures (`apps/mobile/src/__tests__`). 247/247 passed on this commit.
- **R**: rendered in real engines (`apps/mobile/e2e/phone.spec.ts`): iPhone 13 WebKit (standing in for WKWebView), Pixel 7 Chromium (standing in for the Android WebView), iPhone SE WebKit, and both dark variants. 40/40 passed (8 tests × 5 projects).
- **N**: native, on a simulator, emulator or device. **Not run for any journey** (see Blockers).

Nothing below is native evidence or store acceptance.

## Customer journeys

| Journey | Original criterion | U | R | N |
|---|---|---|---|---|
| Sign-in (Core companion handoff, S256) | Browser sign-in, credential-free callback, one-time redemption, QA/production separated | `sign-in.test.ts` 14, `session-lifecycle.test.tsx` 12, `qa-profile.test.tsx` 7, `native-lifecycle-harness.test.tsx` 3 | "sign-in is accessible, fits the screen and calls no API" | NOT RUN |
| Protected session storage | Tokens only in OS secure storage; nothing in page storage | `session-keeper.test.ts` 5; Rust `cargo test` 3 (identity/name checks before any store) | n/a | NOT RUN (iOS Keychain; Android Keystore built, not run) |
| Workspace isolation and switching | Data and actions pinned to the selected workspace; late answers dropped | `workspaces.test.tsx` 8 | "every tab renders… talks only to Gravitre" | NOT RUN |
| Approvals (list, detail, approve/reject, reject reason) | Core's answer decides; unconfirmed decisions held, never resent automatically | `approvals-screen.test.tsx` 8, `approval-detail.test.ts` 3, `decide.test.ts` 12 | "detail views and forms are accessible and fit the screen" | NOT RUN |
| Unlock before approving (Face ID / screen lock) | Cancelled unlock sends nothing; confirmed sends once | `approval-lock.test.ts` 7 | "Face ID before an approve…" | NOT RUN (needs biometric hardware) |
| Assignments (list, detail) | Core's state and refusals shown as-is | `assignments.test.ts` 13, `assignments-screen.test.tsx` 6, `native-lists.test.tsx` 7 | "every tab renders…" | NOT RUN |
| Activity | 503 shown as unavailable, not empty | `activity.test.tsx` 7 | "every tab renders…" | NOT RUN |
| Today, Agents, Settings, account sheet | Counts from Core; admin-only data only for admins | `today.test.tsx` 8, `agents-settings.test.tsx` 18, `native-account.test.tsx` 5 | "Today, Agents and Settings…" | NOT RUN |
| Shell, splash, theme, accessibility | 44 px targets, axe clean, fits at 2× text, light/dark | `native-shell.test.tsx` 7, `splash.test.tsx` 4, `theme.test.ts` 5 | "doubled text size still fits…", "Settings light/dark picker…" | NOT RUN |

## Voice and Nexus journeys

| Journey | Original criterion | U | R | N |
|---|---|---|---|---|
| Ask (Nexus conversation) | Saved only when Core confirms; refusals stated | `ask.test.tsx` 10, `native-chat.test.tsx` 7 | "every tab renders…" | NOT RUN |
| Talk (push-to-talk via `/api/voice`) | Tap per turn; outcome reported from Core, not assumed | `voice.test.tsx` 17 | "every tab renders…" | NOT RUN: microphone and playback need a device |
| Driving mode (D1 to D10) | State only, no answer text, no taps | `driving-state.test.ts` 11, `driving-session.test.ts` 13, `native-driving.test.tsx` 5 | "Driving mode layout: state only…" | Not reachable in the app by design until Voice publishes the hands-free contract; D6 awaits a founder and security decision |
| CarPlay / Android Auto scenes (C1, A1) | Data only; never shows content | `car-scenes.test.ts` 16 | n/a | Not started (C1 needs Apple's entitlement); blocked (A1 has no eligible category) |

## Distribution preparation

| Item | State on this commit | Owner / next step |
|---|---|---|
| Identities | `app.gravitre.mobile` (production) and `app.gravitre.mobile.qa` (QA, `gravitre-qa` scheme only), separate secure stores | Done |
| Android build | 2026-12-13, rebuilt on `development` `553bef4a6` with `tauri android build --debug --target aarch64 --apk` (Tauri CLI 2.13.0, NDK 27.2, compileSdk/targetSdk 37 and minSdk 26 as set in the tracked `app/build.gradle.kts`). Production: `app.gravitre.mobile`, "Gravitre", sha256 `3845f6ef…98af`. QA (`--config src-tauri/tauri.qa.conf.json`): `app.gravitre.mobile.qa`, "Gravitre QA", its own `qa/MainActivity`, deep-link scheme `gravitre-qa`, sha256 `0b8e4bb4…5d1a`. Both are arm64-v8a only and contain the audio-session plugin classes. Merged permissions, checked with aapt2: INTERNET, RECORD_AUDIO, MODIFY_AUDIO_SETTINGS and BLUETOOTH (≤ API 30) from the audio-session plugin, USE_BIOMETRIC/USE_FINGERPRINT from the biometric plugin, and ACCESS_LOCAL_NETWORK from Tauri 2.13.0's own Android library. Debug-signed by the toolchain only, no release signing; not installed, run or distributed. A QA build rewrites the tracked `AndroidManifest.xml` deep-link scheme to `gravitre-qa`: restore it (`git checkout`) before committing | Done (build only) |
| iOS build | Not built: needs macOS with Xcode | Release owner: Mac runner |
| Privacy strings, iOS | `NSMicrophoneUsageDescription`, `NSFaceIDUsageDescription` in `Info.ios.plist` | Done |
| Android microphone permission | **Resolved** after this record: the Android project is now tracked (`src-tauri/gen/android`), `RECORD_AUDIO` is in its manifest, and both identities' debug APKs request it (checked with aapt2). Runtime prompt on a device: NOT RUN | Done (build); device check with the native run |
| **Store icons** | **Gap.** The bundle points at one 128 px desktop icon. App Store needs 1024 px; Play needs an adaptive icon and 512 px listing icon | Front with the founder's brand assets: `tauri icon` from a 1024 px source |
| Production CSP | **Resolved** after this record. The production `connect-src` is `'self'` plus Gravitre's origins only; localhost moved to `devCsp`, which Tauri applies to `tauri dev` and never to a built app. A QA build gets a CSP naming exactly its two disposable QA origins: `--config "$(node qa/qa-csp.mjs)"` (https and non-production only, otherwise it refuses). Without that config, a QA build keeps the production CSP and reaches no QA origin (fails closed). Tests: `src/__tests__/csp-profiles.test.ts` | Done |
| Version | `0.1.0` in `tauri.conf.json`; no build-number scheme yet | Release owner |
| Signing, TestFlight, Play Console | Not authorized | Release owner |
| Store review notes, privacy labels, data-safety form | Not started | Release owner with Front's data inventory |

## Blockers to native qualification

- **Android:** a runner with hardware acceleration (KVM) or a USB device. This cloud runner has no `/dev/kvm`, so the emulator can't boot. Everything else (SDK, NDK, targets, generated project) is in place.
- **iOS:** a macOS host with Xcode and a simulator.
- With either, `pnpm qa:native-lifecycle -- --platform android|ios` runs the five lifecycle cases (the fifth, interrupted or expired sign-in and the safe start-again prompt, added for directive 7656536360 item 10) once a native driver is attached; it reports blocked, never passed, until then.
