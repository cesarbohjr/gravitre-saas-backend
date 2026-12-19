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
| Android build | 2026-12-13, rebuilt on `development` `553bef4a6` with `tauri android build --debug --target aarch64 --apk` (Tauri CLI 2.13.0, NDK 27.2, compileSdk/targetSdk 37 and minSdk 26 as set in the tracked `app/build.gradle.kts`). Production: `app.gravitre.mobile`, "Gravitre", sha256 `3845f6ef…98af`. QA (`--config src-tauri/tauri.qa.conf.json`): `app.gravitre.mobile.qa`, "Gravitre QA", its own `qa/MainActivity`, deep-link scheme `gravitre-qa`, sha256 `0b8e4bb4…5d1a`. Both are arm64-v8a only and contain the audio-session plugin classes. Merged permissions, checked with aapt2: INTERNET, RECORD_AUDIO, MODIFY_AUDIO_SETTINGS and BLUETOOTH (≤ API 30) from the audio-session plugin, USE_BIOMETRIC/USE_FINGERPRINT from the biometric plugin, and ACCESS_LOCAL_NETWORK from Tauri 2.13.0's Android library debug source set (debug builds only; see store prep O4). Debug-signed by the toolchain only, no release signing; not installed, run or distributed. A QA build rewrites the tracked `AndroidManifest.xml` deep-link scheme to `gravitre-qa`: restore it (`git checkout`) before committing | Done (build only) |
| iOS build | Not built: needs macOS with Xcode | Release owner: Mac runner |
| Privacy strings, iOS | `NSMicrophoneUsageDescription`, `NSFaceIDUsageDescription` in `Info.ios.plist` | Done |
| Android microphone permission | **Resolved** after this record: the Android project is now tracked (`src-tauri/gen/android`), `RECORD_AUDIO` is in its manifest, and both identities' debug APKs request it (checked with aapt2). Runtime prompt on a device: NOT RUN | Done (build); device check with the native run |
| **Store icons** | **Source and build assets done** (`c6e064655`): 1024 px RGB App Store icon, iOS AppIcon set, Android mipmaps and adaptive icon, bundle icon points at `icons/icon.png`; unit-guarded (`app-icons.test.ts`). Play 512 px listing upload and on-device look: NOT RUN | Founder: listing upload with O6; brand sign-off |
| Production CSP | **Resolved** after this record. The production `connect-src` is `'self'` plus Gravitre's origins only; localhost moved to `devCsp`, which Tauri applies to `tauri dev` and never to a built app. A QA build gets a CSP naming exactly its two disposable QA origins: `--config "$(node qa/qa-csp.mjs)"` (https and non-production only, otherwise it refuses). Without that config, a QA build keeps the production CSP and reaches no QA origin (fails closed). Tests: `src/__tests__/csp-profiles.test.ts` | Done |
| Version | `0.1.0` in `tauri.conf.json`; no build-number scheme yet | Release owner |
| Signing, TestFlight, Play Console | Not authorized | Release owner |
| Store review notes, privacy labels, data-safety form | Not started | Release owner with Front's data inventory |

### Android build-order reproducibility (directive 7663263182, 2026-12-13)

Checked from fresh sparse scratch checkouts of baseline `aa9141cbf`, debug arm64 builds, inspected with aapt2. Both orders were run: production → QA (A) and QA → production (B). The Rust build cache was shared with the main worktree (a cold cache does not fit on this runner's disk). Build only: nothing was installed, run, signed or distributed.

| Order | Build | Package / label | Deep-link scheme in APK | Activity | Tracked source after |
|---|---|---|---|---|---|
| A | production | `app.gravitre.mobile` / Gravitre | `gravitre` | `app.gravitre.mobile.MainActivity` | clean |
| A | QA | `app.gravitre.mobile.qa` / Gravitre QA | `gravitre-qa` | `app.gravitre.mobile.qa.MainActivity` | **changed**: `AndroidManifest.xml` scheme `gravitre` → `gravitre-qa` |
| B | QA | `app.gravitre.mobile.qa` / Gravitre QA | `gravitre-qa` | `app.gravitre.mobile.qa.MainActivity` | **changed**, same line |
| B | production | `app.gravitre.mobile` / Gravitre | `gravitre` | `app.gravitre.mobile.MainActivity` | clean (the production build writes the line back) |

**Result.**
- **Identity and scheme:** every APK carries the intended identifier, label, activity and scheme in either order. No build produced a wrong-identity APK.
- **Tracked source:** stays clean after a production build. It does not stay clean after a QA build.

**Exact owned build step that changes tracked configuration.**
- **Where:** `tauri-plugin-deep-link` 2.6.3 (`Cargo.lock`), in `build.rs`. It calls `tauri_plugin::mobile::update_android_manifest("DEEP LINK PLUGIN", "activity", …)` during the Rust build.
- **What it writes:** the build's `plugins.deep-link.mobile` scheme, between the `DEEP LINK PLUGIN. AUTO-GENERATED` markers in the tracked `src-tauri/gen/android/app/src/main/AndroidManifest.xml`.
  - `tauri.conf.json` sets `gravitre`.
  - `tauri.qa.conf.json` sets `gravitre-qa`.
- **Trigger:** `tauri android build … --config src-tauri/tauri.qa.conf.json`.
- **When:** the line is rewritten before Gradle runs, so it is changed even when the build fails later.
- **Ownership:** Front owns the build command and the tracked manifest. The plugin is upstream.

**Cache guard (working as designed).** On every identity switch with a shared Rust cache, including the first build in a new checkout, Gradle stopped with Front's guard: "Tauri's generated Kotlin for <identifier> is missing (the Rust build was cached for the other identity). Run `cargo clean -p tauri -p wry --target <rust target>`". After that clean, each build passed. This happened in all four builds. It fails closed; it does not mix identities.

**Containment, decided by Front (founder: "the QA build manifest is yours", 2026-12-13).** Options 1 and 2 are applied. Option 3 is not, because of disk cost. The check is `apps/mobile/src/__tests__/android-manifest.test.ts`, part of the phone suite. It fails if the tracked manifest's deep-link block names anything other than `gravitre`, if the plugin markers are missing, or if a scheme appears outside the block. Three mutations were all caught.

**CI placement (directive 7663727214).**
- **Gap:** no workflow runs the phone suite (`apps/mobile` vitest). This is reported here rather than wired; no workflow was added or activated.
- **Where the guard runs in CI:** the same guard is also in the web suite, `apps/web/__tests__/meta/android-manifest-canonical.test.ts`, which `ci.yml` runs (`pnpm test`, on pushes and PRs to `main`). It checks the real tracked manifest and fixtures for production-only (passes), QA, mixed in either order, missing markers, and a scheme outside the block (all rejected).
- **Mutations:** a QA-only and a mixed tracked manifest each fail it. Web `tsc` and eslint are clean.
- **Unchanged:** scratch-only QA procedure, the Rust cache and build flags.

The original proposal follows.
1. **Process (no code change):**
   - Build QA only in a scratch checkout or worktree, never in the checkout that commits.
   - If a QA build runs in a working checkout, run `git checkout -- apps/mobile/src-tauri/gen/android/app/src/main/AndroidManifest.xml` before committing. A production build also restores the line.
2. **Check (small, Front-owned, for review):** add a unit test that fails if the tracked manifest's deep-link block names any scheme other than `gravitre`. A QA-contaminated manifest then can't pass the phone suite or be committed unnoticed.
3. **Cache:** give each identity its own `CARGO_TARGET_DIR`, for example `target/` and `target-qa/`. Switching identities then needs no `cargo clean`. This costs disk, a full Rust Android cache per identity.

No release workflow was edited and no earlier Android build was restaged.

## Packaged network destinations, from source (directive 7664673720, 2026-12-13)

Source review at `0b082a6e3`. This is **component evidence only**: no package was built, installed or captured for this table. The desktop and phone apps share one client core (`apps/desktop/src/lib`, imported by the phone as `@companion`, `apps/mobile/vite.config.ts`).

Origins by build. **Release:** app `https://gravitre.app` (and `https://www.gravitre.app`), API `https://gravitre-saas-backend-production.up.railway.app` (`apps/desktop/src/lib/profile.ts` `PRODUCTION_PROFILE`; phone `apps/mobile/src/lib/profile.ts`). **QA:** exactly `VITE_GRAVITRE_QA_APP_BASE` and `VITE_GRAVITRE_QA_API_BASE` (https, never a production origin), with the QA CSP from `qa/qa-csp.mjs` in each app and deep-link scheme `gravitre-qa`.

| Flow | Who makes the request | Destination | Source |
|---|---|---|---|
| Sign-in start | **System browser** (desktop: Rust `open_web_deep_link` → `tauri_plugin_shell` open; phone: `@tauri-apps/plugin-opener` `openUrl`) | `{app}/desktop/connect?…` (desktop) or `{app}/mobile/connect?…` (phone). The web page, not the app, calls Core's `POST /api/auth/companion-session` with the S256 challenge | `apps/desktop/src/views/SignIn.tsx:13`, `apps/desktop/src/lib/api.ts:514` (`openWeb`), `apps/desktop/src-tauri/src/lib.rs:47`, `apps/desktop/src-tauri/src/links.rs`; `apps/mobile/src/lib/sign-in.ts:52` (`connectPath`), `apps/mobile/src/main.tsx:19` |
| Sign-in return | **OS deep link** into the app (`gravitre://auth` or `gravitre-qa://auth`); no network | — | `apps/desktop/src/App.tsx:356`, `apps/mobile/src/lib/sign-in.ts` |
| Handoff redemption | **Webview** `fetch` | `POST {api}/api/auth/companion-handoff` | `apps/desktop/src/lib/handoff.ts:87` |
| Session refresh / sign-out | **Webview** `fetch` | `POST {api}/api/auth/companion-refresh`, `POST {api}/api/auth/companion-logout` | `apps/desktop/src/lib/api.ts:224`, `apps/desktop/src/lib/session.ts:249` |
| Connected API activity | **Webview** `fetch`, bearer token | `{api}/api/auth/me`, `/api/approvals`, `/api/agent-jobs`, `/api/agents`, `/api/conversations`, `/api/assistant/chat`, `/api/activity/recent`, `/api/metrics/home-reports`, `/api/org/role-permissions` | `apps/desktop/src/lib/api.ts:276` (`request`) |
| Talk (tap to record; provider-free on the device) | **Webview** `fetch` to Core only. Speech providers are called by Core, never by the app | `GET {api}/api/voice/status`, `POST {api}/api/voice/stt`, `POST {api}/api/voice/tts` | `apps/desktop/src/lib/api.ts:477-496`; callers `apps/desktop/src/components/useVoice.ts`, `apps/mobile/src/screens/Voice.tsx` |
| Desktop release check | **Webview** `fetch` | Release: `https://gravitre.app/desktop/latest.json`. QA: `{QA app}/desktop/latest.json` | `apps/desktop/src/lib/api.ts:537`, `profile.ts` `releaseFeed` |
| Vendor logos | **Webview** image load (`img-src 'self' data: https:`, not narrowed by D-2) | `{session app}{logo path}` | `apps/desktop/src/ui.tsx:169-172` |
| Opening a page or result link | **System browser** | A Gravitre path on `{app}`, or a plain https link that `safeLink` accepts | `apps/desktop/src/lib/api.ts:514`, `apps/desktop/src/lib/links.ts`; phone `apps/mobile/src/main.tsx:19`, `apps/mobile/src/lib/open-link.ts` |
| Driving socket (**off**, not reachable from the app) | **Native** Rust WebSocket on the phone, not the webview | `wss://{api host}/api/voice/pipecat/ws`, host approved per app identity (production host for `app.gravitre.mobile`, the QA API host for the QA identity) | `apps/mobile/src-tauri/src/voice_socket.rs`, `apps/mobile/src/lib/driving-session.ts:60` |
| Sign-in storage | Native, local only (Keychain, Credential Manager, Secret Service, Android Keystore); no network | — | `apps/desktop/src-tauri/src/lib.rs:61`, `apps/mobile/src-tauri/src/lib.rs:63` |

Desktop Rust makes no HTTP request of its own. There is no updater plugin; the release check is the webview `fetch` above. `open_web_deep_link` resolves relative paths against the runtime `GRAVITRE_APP_BASE` (default `https://gravitre.app`), but the page always passes an absolute URL from `safeLink`.

### Package smoke-test plan (not run; needs an authorized package and a synthetic account)

1. **Builds:** QA packages only, built with the QA CSP step (desktop runbook "Content security policy"; phone `--config "$(node qa/qa-csp.mjs)"`). The release-configuration pass runs only after signing is approved.
2. **Capture:** record every DNS lookup and TCP/TLS connection for the app process and the system browser separately. Linux: `strace -f -e connect` in a network namespace with a logging resolver, as in the runbook's row-12 method. macOS/Windows/phones: an OS-level DNS and connection log, or a logging proxy that doesn't decrypt traffic.
3. **Steps** (synthetic account, no writes beyond sign-in and sign-out):
   - launch signed out: expect zero egress;
   - start sign-in: only the browser reaches `{QA app}`;
   - return by deep link: the app reaches only `{QA api}` (`companion-handoff`);
   - open Home, Approvals, Assignments, Activity and Ask: `{QA api}` reads only;
   - Talk once with a canned clip: `voice/status`, `stt`, `tts` to `{QA api}`;
   - desktop release check: `{QA app}/desktop/latest.json`;
   - sign out: `companion-logout`.
4. **Pass:** the app process reaches only `{QA api}` and `{QA app}`, and the browser only `{QA app}` and the sign-in pages it loads. Zero production hosts, zero speech-provider or other third-party hosts from the app, no Driving socket. Record host, process, step and package sha256.
5. **Not covered:** Driving and locked-phone behaviour (held), device permission prompts, release configuration until signing is approved.

## Blockers to native qualification

- **Android:** a runner with hardware acceleration (KVM) or a USB device. This cloud runner has no `/dev/kvm`, so the emulator can't boot. Everything else (SDK, NDK, targets, generated project) is in place.
- **iOS:** a macOS host with Xcode and a simulator.
- With either, `pnpm qa:native-lifecycle -- --platform android|ios` runs the five lifecycle cases (the fifth, interrupted or expired sign-in and the safe start-again prompt, added for directive 7656536360 item 10) once a native driver is attached; it reports blocked, never passed, until then.
