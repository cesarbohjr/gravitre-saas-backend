# Gravitre for phones — approach and status (FRONT-007)

## Decision

A Tauri 2 mobile target on the same React 19 / Vite 6 / TypeScript stack as the desktop companion.

Evidence from the repository:

- The desktop companion already shares code with web through an `@web` alias.
- 12 of its 14 `src/lib` modules import nothing from Tauri. This app reuses them through `@companion`:
  - session parsing and the sign-in code;
  - the API client with single-use refresh;
  - Core-receipt wording;
  - unconfirmed-decision recovery.
- Approvals behaviour therefore cannot drift between desktop and phone. There is one implementation, with tests in both apps.
- Tauri 2 builds iOS and Android from the same crate (`tauri ios`, `tauri android`). The rejected alternatives are:
  - React Native or Expo, which needs a second UI stack;
  - a PWA, which has no Keychain or Keystore for tokens.

## What this first slice does

| Area | Behaviour | Where |
|---|---|---|
| Sign-in | The phone shows a 6-character code and opens `gravitre.app/mobile/connect?code=…` in the browser. It accepts `gravitre://auth` only for the sign-in it started, within 5 minutes, with the same code. Other links are ignored and nothing is saved. API hosts are restricted to Gravitre's. | `src/lib/sign-in.ts`, `src/screens/SignIn.tsx`, web `app/mobile/connect` |
| Session storage | Tokens are stored only in platform secure storage, through native `secret_*` commands. On iOS that is the Keychain, via keyring apple-native. A save counts only when the value reads back. If the store refuses, the session is kept in memory for this launch only, and the screen says the sign-in won't be remembered. Tokens are never written to localStorage or sessionStorage, and a test checks this. | `src/lib/secure-store.ts`, `src/lib/session-keeper.ts`, `src-tauri/src/lib.rs` |
| Approval detail | Decisions are made only from a request's detail, never from the list. The detail shows what will happen, why it is waiting, risk, SLA and approvals received, using the web Approvals view model, so the wording matches web. Web links open on gravitre.app. A request Core lists for another environment can't be decided on the phone, and the screen says where to decide it. Reject takes an optional reason of up to 500 characters, trimmed, sent once. | `src/lib/approval-detail.ts`, `src/screens/ApprovalDetail.tsx` |
| Approvals | Approve and reject each send one request, with no retry. When no answer comes back (offline, a timeout or a 5xx), the request is held per workspace and survives an app restart. The buttons stay hidden until Core's history settles the request, or the person taps "I checked, let me decide again". A 409 reads "Someone already decided this". Core's refusal text is shown as is. "Approved" appears only when Core's answer says so. | `src/lib/decide.ts`, `src/screens/Approvals.tsx` |
| Interruption | Core's lists are read again when the app returns to the foreground and when the connection comes back. Nothing in flight is re-sent. | `src/lib/lifecycle.ts` |
| Offline | Decisions are turned off, and the screen says "Nothing is queued". | `src/lib/decide.ts` |
| Workspace | Decisions are pinned to the signed-in workspace. A changed workspace sends nothing and says so. | `src/App.tsx`, `src/lib/decide.ts` |
| Sign-out | Clears the Keychain entry and every held decision, so the next account is never told about "your earlier decision". | `src/App.tsx` |

## Slice 3: Assignments (FRONT-007)

| Area | Behaviour | Where |
|---|---|---|
| Sections | A bottom tab bar switches between Approvals and Assignments. Both screens are keyed by the signed-in workspace and environment, so a change of workspace remounts them and drops what the previous one showed. | `src/App.tsx` |
| List | Core's own assignment list (`GET /api/agent-jobs`), mapped with the desktop companion's `toAssignment`, so status words match desktop. Waiting for a person comes first, then running, then the rest. The list never offers a decision. A list that arrives after the workspace changed is dropped. | `src/screens/Assignments.tsx` |
| Detail | Objective, Core's approval prompt or outcome, and the plan with each step's state. Approve and reject appear only when Core shows the assignment waiting; Pause only when it shows it running. | `src/screens/Assignments.tsx` |
| Decisions | The same rules as approvals and as desktop: one request per tap, no retry, nothing sent or queued offline, the workspace checked just before sending. No answer (lost connection, timeout, 5xx) holds an approve or reject per workspace until Core's list settles it, using the desktop's `reconcileJobs`. A pause with no answer is never called done and isn't held. Core's refusal is shown as written. The reject reason is trimmed and capped at 500 characters. | `src/lib/assignments.ts` |
| Role | Without `approve_writes` in Core's capabilities the buttons are off and the screen says an admin can decide. Unknown capabilities leave them on, as on desktop; Core enforces the role either way. | `src/screens/Assignments.tsx` |

Slice 3 checks: `vitest` 47 tests (17 new). Ten mutations were each caught by a failing test: no hold guard, sending offline, no workspace check, a pause held or called done, an untrimmed reason, deciding a non-waiting assignment, waiting not listed first, the role ignored, a stale-workspace list shown, and no re-read after a decision.

## Slice 4: Workspace switching (FRONT-007)

| Area | Behaviour | Where |
|---|---|---|
| Choices | Only the workspaces Core lists for this person in `GET /api/auth/me` (`organizations`), without duplicates. With one workspace the header names it and offers no picker. | `src/lib/workspaces.ts`, `src/screens/WorkspacePicker.tsx` |
| Switch | A workspace Core doesn't list, or a switch before Core has answered, is refused and nothing is saved. A switch saves the session with the new `orgId` and keeps the environment, through the same secure keeper as sign-in; if it can't be kept securely the notice says so. | `src/lib/workspaces.ts` |
| Isolation | Every request after a switch carries the new `x-org-id`, because `createApi` reads the session. Approvals and Assignments are keyed by workspace, so the old workspace's list disappears at once, before the new one answers. Core is asked again who the person is, from inside the new workspace. Core still enforces membership on every request; the phone adds no access rules of its own. | `src/App.tsx` |

Slice 4 checks: `vitest` 55 tests (8 new). Five mutations were each caught by a failing test: accepting an unlisted workspace, resetting the environment, offering duplicates, not remounting the lists on a switch, and not re-reading Core's profile after a switch.

## Slice 5: Activity (FRONT-007)

| Area | Behaviour | Where |
|---|---|---|
| Feed | Core's own `GET /api/activity/recent`, newest first, grouped by day. It uses desktop's wording (title, who, status, what it reported, approval) through helpers moved into the shared model, so both apps say the same thing. Read-only: nothing on this screen acts on anything. | `src/lib/activity.ts`, `src/screens/Activity.tsx` |
| Links | A link opens only if desktop's `safeLink` allows it: https (or a local dev server), no username or password, and no `javascript:`, `file:` or custom schemes. Gravitre links carry the workspace and environment. | `src/lib/activity.ts` |
| Workspace | The tab is keyed by workspace, so a switch drops the old feed at once. A feed that arrives after the switch is dropped. | `src/App.tsx`, `src/screens/Activity.tsx` |
| States | Loading, empty, Core's refusal shown as written with Try again, an offline notice, and a re-read on resume. | `src/screens/Activity.tsx` |

Slice 5 checks: `vitest` 76 tests (6 new); `tsc -b`, `vite build`. Desktop is unchanged after the helper move: vitest 111/111, node 11/11, `tsc`. Five mutations were each caught by a failing test: a stale feed shown, a raw link opened, no remount on a switch, not newest first, and Try again not wired.

## Slice 6: Ask (Nexus) (FRONT-007)

| Area | Behaviour | Where |
|---|---|---|
| Conversations | Core's own conversation list and history (`/api/conversations`, `/messages`), the same calls desktop makes. | `src/screens/Ask.tsx`, shared `apps/desktop/src/lib/api.ts` |
| Asking | A new conversation is created only when the first message is sent, then `POST /api/assistant/chat` streams the answer. The phone sends no `surface`, either when it creates the conversation or on `/api/assistant/chat`, because Core's `ConversationSurface` has no `"mobile"` value and Front does not label the phone as desktop. Spoken turns are still `voice` and desktop is still `desktop`. | `src/screens/Ask.tsx` |
| Approvals | A task the answer started that is waiting for approval shows "Waiting for approval" with a button to the Approvals tab. Ask never approves anything itself. | `src/screens/Ask.tsx`, `src/App.tsx` |
| Uncertain send | Offline: nothing is sent. No answer, or a 5xx: "The answer didn't come through, and Gravitre may still have received your message. Check this conversation and Approvals before asking again." The message is not resent automatically. A 4xx shows Core's own text. | `src/screens/Ask.tsx` |
| Workspace | The tab is keyed by workspace. An answer, or a new conversation, that arrives after a switch is dropped, and nothing is asked in the new workspace on the old one's behalf. Stop aborts the request. | `src/App.tsx`, `src/screens/Ask.tsx` |

Slice 6 checks: phone `vitest` 99 (9 new); `tsc -b`, `vite build`. Desktop is unchanged by the optional surface: vitest 121, node 11/11, `tsc`, `vite build`. Seven mutations were each caught by a failing test: surface sent as desktop, offline guard removed, unknown outcome not mapped, late answer patched after a switch, a conversation created in the old workspace still asked in, the approval link not shown, and the shared client always sending a surface. A follow-up fix (the chat call still sent `desktop` in `104fb83de`) added three more, all caught.

## Slice 7: Talk (Voice) (FRONT-007)

| Area | Behaviour | Where |
|---|---|---|
| Where | A Type/Talk switch in the Ask tab (five tabs don't fit a 390 px screen). | `src/App.tsx` |
| Availability | Core's `/api/voice/status`. Off, or not reachable: it says why and offers no Talk button. | `src/screens/Voice.tsx`, shared `api.voiceStatus` |
| A turn | Tap Talk to record, Send to stop. The recording goes to `/api/voice/stt`, the words to `/api/assistant/chat` as a spoken turn (`surface: "voice"`, a value Core has), and the answer is written and spoken through `/api/voice/tts`. The first turn creates a conversation with no surface; later turns continue it. Recording prefers `audio/mp4` (iOS WebKit), then webm or ogg. | `src/screens/Voice.tsx` |
| Uncertain send | Same rule as Ask: offline, the microphone isn't opened and nothing is sent. No answer: "may still have received what you said", never resent. A refusal shows Core's text. If the answer can't be played, it is still written. | `src/screens/Voice.tsx` |
| Approvals | An answer waiting on approval shows "Waiting for approval" with a button to Approvals. Voice approves nothing. | `src/screens/Voice.tsx` |
| Lifecycle | Each turn is numbered. Leaving Talk, switching workspace or signing out ends the turn: a late step makes no next request, adds no line and plays nothing. Going to the background drops a recording unsent, frees the microphone and stops playback. | `src/screens/Voice.tsx` |
| Native | iOS: `NSMicrophoneUsageDescription` in `src-tauri/Info.ios.plist`, merged by the Tauri CLI. CSP: `media-src 'self' blob:` so the spoken answer can play. Android: `RECORD_AUDIO` is declared in the tracked Android project (`src-tauri/gen/android/app/src/main/AndroidManifest.xml`). | `src-tauri/` |

Also fixed here: every phone screen re-read Core whenever the app re-rendered, because `stillCurrent` was a new function each render. It is now one function per workspace (`useMemo` on org and environment). The Talk app test caught it: `/api/voice/status` was read three times after one switch.

Slice 7 checks: phone `vitest` 112 (13 new); `tsc -b`, `vite build`, `cargo test` 3/3; `tauri.conf.json` and `Info.ios.plist` parse. Twelve mutations were each caught by a failing test: surface sent as desktop, offline guard removed, unknown outcome not mapped, workspace check removed, unmount not ending the turn, short recordings sent, background not dropping the recording, approval link hidden, a playback failure not said, every turn starting a new conversation, a blocked microphone not explained, and `stillCurrent` changing every render. One survived, as expected: removing the environment comparison from `stillCurrent`, which can't be observed because every screen is keyed by org and environment and remounts on either change.

## Core requests (routed to Algo)

- **Done:** `client: "mobile"` and the S256 handoff (`e295cdf65`), and server-side sign-out (`/api/auth/companion-logout`), are published and used by the phone.
- **Open, non-blocking:** a `"mobile"` conversation origin. Today both the API (422) and the database constraint (`conversations_surface_check`, SQLSTATE 23514) refuse it. Core's private candidate `c45a285` adds it to both. Front opts in only after the migration is applied and the API is released, changing just the `createConversation(text, null)` call. Until then the phone sends no surface.

## Rendered in real browser engines (FRONT-007)

`apps/mobile/e2e/phone.spec.ts` with `apps/mobile/playwright.config.ts` renders the real `App` in WebKit (iPhone 13, standing in for WKWebView) and Chromium (Pixel 7, standing in for the Android WebView). It uses `e2e/harness.html`, a dev-server-only page that seeds an in-memory session; `vite build` bundles `index.html` alone, so the harness is never shipped. The spec answers Core itself. For Approvals, Assignments, Activity, Ask and Talk it checks:
- axe-core WCAG 2.2 A/AA: no serious or critical violations (the axe-core already pinned through the web app's lockfile, no new dependency);
- no sideways scrolling;
- every visible button, link and select at least 44 × 44 px;
- no script or console errors;
- no request to any origin but the signed-in Gravitre API.

A second test covers the detail views and forms (approval detail and reject form, assignment detail, activity detail, an open conversation), and a third covers sign-in, including the waiting-for-code state, with no request to Core before sign-in. Every screen had zero axe findings at any impact level in both engines.

It found three defects, now fixed: Ask conversation rows were unstyled native buttons, so they had the browser's grey background (muted text failed contrast in WebKit) and were under the target size (Chromium). The Type/Talk switch buttons were 36 px tall. Each of the four checks was shown to fail on a planted fault (a too-small button, a low-contrast row, a thrown error, a request to another host).

Run: `cd apps/mobile && PLAYWRIGHT_BROWSERS_PATH=<pinned browsers> npx playwright test -c playwright.config.ts`. This is not a device or Tauri test: the native shell, Keychain, deep links and the microphone still need a simulator or phone.

## Not run here, and why

| Check | Status | Blocker |
|---|---|---|
| iOS build, simulator or device | NOT RUN | No Xcode or macOS in this container |
| Microphone and playback on a real phone (iOS prompt, Android `RECORD_AUDIO`, MediaRecorder format accepted by `/api/voice/stt`) | NOT RUN | Needs a device; Android also needs the generated project |
| Android build | PASS (build only) | One tracked project (`src-tauri/gen/android`) builds both identities as debug APKs for arm64 (SDK 34, NDK 27.2): `tauri android build --debug --apk --target aarch64` gives `app.gravitre.mobile` ("Gravitre", `gravitre` scheme); adding `--config src-tauri/tauri.qa.conf.json --config "$(node qa/qa-csp.mjs)"` (the CSP for this build's QA origins) gives `app.gravitre.mobile.qa` ("Gravitre QA", `gravitre-qa` scheme). Gradle takes the identity from the config the Tauri CLI writes and refuses any other. Both request `RECORD_AUDIO`, contain no `qa/` harness code, and include the secure-store plugin. Unsigned, not distributed. |
| Android emulator or device | NOT RUN | The cloud runner has no hardware acceleration (`/dev/kvm`), so the emulator can't boot. Needs a runner with KVM or a USB device. |
| Keychain read-back on a real iPhone | NOT RUN | Needs a device or simulator |
| Android secure storage | BUILT, NOT RUN ON A DEVICE | `src-tauri/plugins/secure-store`: AES-256-GCM under a non-exportable Android Keystore key, ciphertext in app-private storage per app identity, bound to identity and name. A value that can't be decrypted is removed and reads as signed out. The plugin registers no page-facing commands; only `secret_*` calls it, after the identity and name checks (Rust unit tests). Not yet exercised on an emulator or device. |
| `gravitre://` deep link registered by the OS | NOT RUN | Needs a device. Configured in `tauri.conf.json` under `plugins.deep-link.mobile` |
| Signing, TestFlight, Play Console | NOT AUTHORIZED | No signing or distribution action is authorized |
| Real sign-in against production | NOT AUTHORIZED | No live provider or customer data |

## What ran here

- `vitest`: 30 tests (slice 2 added 7). Slice 2 mutations, each caught by a failing test: the environment mismatch not blocking, the reason not trimmed, a one-tap Approve in the list, and an empty environment treated as a mismatch.
- Slice 1 `vitest`: 23 tests. Six mutations were each caught by a failing test:
  - no hold guard;
  - sending while offline;
  - no read-back;
  - a web-storage fallback;
  - accepting any code;
  - no foreground re-read.
- `tsc --noEmit` and `vite build` (production bundle).
- `cargo test` on the Linux host: 2 Rust tests on secret-name allow-listing, and on refusing a write when no secure store exists.
