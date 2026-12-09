# FRONT-006 desktop: distribution matrix (prepared, NOT RUN)

Source: `apps/desktop` at 1432900c1 (updated from 5b8828b48). Every row below is **NOT RUN**: no signing, notarization, installer
build on a release host, or device install was authorized or performed. Nothing here is certification.

## Updater configuration, checked against source

| Item | What the source says | File |
|---|---|---|
| App version | 0.4.1 in all three places | `src-tauri/tauri.conf.json`, `src-tauri/Cargo.toml`, `package.json` |
| Published release feed | **0.3.0**, `minimumSupported` 0.3.0, `"signed": false` | `apps/web/public/desktop/latest.json` (served at `https://gravitre.app/desktop/latest.json`) |
| In-app updater | **None.** No `tauri-plugin-updater` dependency, no `plugins.updater` block, no updater public key, no updater capability, `bundle.createUpdaterArtifacts: false` | `Cargo.toml`, `tauri.conf.json`, `capabilities/default.json` |
| What the app does about updates | Reads the release feed (`lib/api.ts` `RELEASE_FEED`), compares versions (`lib/update.ts` `updatePlan`) and links to the release page. It never downloads, installs or verifies a build. | `src/lib/api.ts:512`, `src/lib/update.ts` |
| Feed vs. app today | 0.3.0 < 0.4.1, so a 0.4.1 build reports "current". The README requires the feed to follow `tauri.conf.json` when a release is cut; that is a release step, not a code fix, and was **not** changed here. | `apps/desktop/README.md:43` |
| Windows signing | `bundle.windows.certificateThumbprint: null`, `digestAlgorithm: sha256`, no `signCommand`, no `timestampUrl` | `tauri.conf.json` |
| macOS signing/notarization | `minimumSystemVersion 11.0`; `hardenedRuntime: true`; `entitlements: Entitlements.plist` (**added in 31ecfd596**); still no `signingIdentity` or `providerShortName` | `tauri.conf.json`, `src-tauri/Entitlements.plist` |
| Microphone | `NSMicrophoneUsageDescription` present, and `com.apple.security.device.audio-input` is now in `Entitlements.plist` (31ecfd596). Effect on a signed, notarized build: **NOT RUN** (needs a Developer ID and a Mac). | `src-tauri/Info.plist`, `src-tauri/Entitlements.plist` |
| Credentials | OS store through `keyring` (macOS Keychain, Windows Credential Manager, Linux Secret Service); tokens never in localStorage in the app | `Cargo.toml:31-37`, `src/lib/session.ts` |
| Deep links | Scheme `gravitre`; single-instance forwards links to the running app | `tauri.conf.json` `plugins.deep-link`, `Cargo.toml:27` |
| QA profile (31ecfd596, 1432900c1) | `tauri.qa.conf.json`: product "Gravitre QA", identifier `app.gravitre.desktop.qa`, binary `gravitre-desktop-qa`, scheme `gravitre-qa`, no updater artifacts. The QA build needs https, non-production `VITE_GRAVITRE_QA_APP_BASE` and `VITE_GRAVITRE_QA_API_BASE`; otherwise sign-in shows "This build can't sign in", with **no production fallback**. Each app refuses the other's scheme. Keychain service = app identifier (only the two known identifiers accepted). Web `/desktop/connect` returns to `gravitre-qa` only when `NEXT_PUBLIC_DESKTOP_CALLBACK_SCHEME=gravitre-qa`. | `src/lib/profile.ts`, `src/lib/session.ts`, `src-tauri/src/secrets.rs`, `apps/web/lib/desktop-callback.ts` |
| Unsigned artifacts at head (Linux, identity check only) | `Gravitre_0.4.1_amd64.deb` sha256 `961a2cb4a51f765025c7c73c1a342b2d811da9bb2f28c1568c041999fd6b51f3` (package `gravitre`, `/usr/bin/gravitre-desktop`); `Gravitre-QA_0.4.1_amd64.deb` sha256 `0dae83a7be0ee941164ec198fd8e9cb8674945b1ba8d1620d0533dbd99e419ac` (package `gravitre-qa`, `/usr/bin/gravitre-desktop-qa`). They install side by side. QA built with placeholder origins. | `evidence/desktop/` |

## Matrix (Windows 10/11 x64; macOS 11+ Apple silicon and Intel)

| # | Case | Expected | Windows prerequisite | macOS prerequisite | Status |
|---|---|---|---|---|---|
| 1 | Fresh install | Installs, launches, signs in by the browser code flow, token in the OS store | Code-signing cert (EV or OV) + `certificateThumbprint`/`signCommand` + timestamp URL; NSIS `.exe` and `.msi` from `tauri build` | Developer ID Application cert, `signingIdentity`, entitlements incl. audio-input, notarization credentials (Apple ID/app password or API key), stapling | NOT RUN |
| 2 | SmartScreen / Gatekeeper first run | No "unknown publisher" / "can't be opened" | Signed + reputation (EV gives it at once) | Notarized + stapled | NOT RUN |
| 3 | Update 0.4.1 → next | Feed shows "available"/"required"; download page opens; installing over keeps the session (same keychain entry) and prefs | Feed updated in the same release; same `identifier` `app.gravitre.desktop` | same | NOT RUN (manual update only: no in-app updater) |
| 4 | Invalid or tampered signature | Installer refused by the OS; app never runs | Tamper one byte of a signed `.exe`/`.msi`; Authenticode check fails | Tamper a signed `.app`; `codesign --verify` and Gatekeeper refuse | NOT RUN. A signed in-app updater would also need an updater key pair (private key held by the release owner, public key in `tauri.conf.json`) and its own invalid-signature test |
| 5 | Rollback | Reinstalling the previous version keeps the session or asks to sign in again; never a broken state | Keep the previous signed installer published | Keep the previous notarized `.dmg` | NOT RUN |
| 6 | Uninstall | App removed. Today the keychain/Credential Manager entry and WebView data **remain** (no uninstall hook). Policy decision needed | NSIS uninstaller | Drag to Trash | NOT RUN, product decision open |
| 7 | Microphone permission | First Voice use prompts; a refusal, a missing chosen mic, no mic, and a busy mic each get their own fix in the status line (5b8828b48) | Windows privacy settings | Entitlement + TCC prompt | Local unit evidence only (4 cases); device NOT RUN |
| 8 | Deep link while running / closed | `gravitre://auth` reaches the single running instance; mismatched code refused | Scheme registered by installer | Scheme in bundle | Local unit evidence only (earlier packages); device NOT RUN |
| 9 | Logout | Token removed from the OS store, per-user caches cleared | — | — | Local unit evidence (`store-sign-out`, `session-keychain`); device NOT RUN |

## Who supplies what

| Prerequisite | Owner |
|---|---|
| Windows code-signing certificate and signing host | Release owner (human) |
| Apple Developer ID cert, notarization credentials; review of the entitlements file Front added | Release owner (human) |
| Updater key pair and decision to add `tauri-plugin-updater` | Release owner; Front implements after the decision |
| Clean Windows and macOS test devices (and an Intel Mac) | QA / release owner |
| Feed (`latest.json`) moved to the released version | Release owner, at release |
| Uninstall credential-clearing policy | Product |
| Real QA origins (web + API, https, non-production) and a QA callback deployment with `NEXT_PUBLIC_DESKTOP_CALLBACK_SCHEME=gravitre-qa` | Release owner / Algo |

## QA-profile cases to run on devices (all NOT RUN)

| Case | Expected |
|---|---|
| Install QA and production on one machine | Two apps, two names, two binaries; both launch |
| `gravitre://auth?...` while only QA is installed | Not handled by QA (refused) |
| `gravitre-qa://auth?...` opened in production | Refused |
| Sign in to QA, then open production | Production has no session (separate keychain service) |
| QA built without QA origins, or with a production origin | "This build can't sign in"; no request to production |

FRONT-007 (mobile) is postlaunch and isn't in this matrix.
