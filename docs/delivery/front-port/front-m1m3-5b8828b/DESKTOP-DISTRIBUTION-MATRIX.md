# FRONT-006 desktop: distribution matrix (prepared, NOT RUN)

Source: `apps/desktop` at 5b8828b48. Every row below is **NOT RUN**: no signing, notarization, installer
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
| macOS signing/notarization | `minimumSystemVersion 11.0`; no `signingIdentity`, no `providerShortName`, **no entitlements file** | `tauri.conf.json`, `src-tauri/Info.plist` |
| Microphone | `NSMicrophoneUsageDescription` present. With the hardened runtime that notarization requires, macOS also needs `com.apple.security.device.audio-input` in an entitlements file, which doesn't exist yet. **Without it, a signed and notarized build can't use the microphone.** | `src-tauri/Info.plist` |
| Credentials | OS store through `keyring` (macOS Keychain, Windows Credential Manager, Linux Secret Service); tokens never in localStorage in the app | `Cargo.toml:31-37`, `src/lib/session.ts` |
| Deep links | Scheme `gravitre`; single-instance forwards links to the running app | `tauri.conf.json` `plugins.deep-link`, `Cargo.toml:27` |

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
| Apple Developer ID cert, notarization credentials, entitlements decision | Release owner (human); Front can draft the entitlements file once the decision is made |
| Updater key pair and decision to add `tauri-plugin-updater` | Release owner; Front implements after the decision |
| Clean Windows and macOS test devices (and an Intel Mac) | QA / release owner |
| Feed (`latest.json`) moved to the released version | Release owner, at release |
| Uninstall credential-clearing policy | Product |

FRONT-007 (mobile) is postlaunch and isn't in this matrix.
