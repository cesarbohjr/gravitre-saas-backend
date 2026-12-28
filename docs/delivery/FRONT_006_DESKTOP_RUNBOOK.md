# FRONT-006 desktop: Windows and macOS build, install, update, rollback and uninstall

**Status: prepared, NOT RUN.** Nothing here has been run on a Windows or macOS device, signed or
notarized. Each step needs the prerequisite named and a person authorized to run it. Results are
recorded in the matrix at the end, never assumed.

Source: `apps/desktop` (Tauri v2), version 0.4.1 in `package.json`, `src-tauri/tauri.conf.json` and
`src-tauri/Cargo.toml` (kept equal by `tests/release-feed-contract.test.mjs`).

## Release preflight: where it stands and the next runnable check (updated `d7cdeee1`)

Three kinds of evidence are kept apart. A Linux QA check is never signing evidence, and signing evidence is never an installed-device result.

| Platform | Done locally (unsigned, Front) | Next runnable check, exact command | Blocked by |
|---|---|---|---|
| Linux (QA package) | `Gravitre QA_0.4.1_amd64.deb`, sha256 `7e59015649efcefc0419ac24a80b339a80e0a2c22efdcd62e75eac5b2fc1db80` (`b8da6233`). Labelling, update channel, CSP, signed-out zero-egress launch. Uninstall flag on the built binary (below). Integration: install and Desktop→Web continuity (7658596149) | Signed-in update request on the QA feed (Integration's signed-in run) | A signed-in QA session (Integration's lane) |
| Windows | Hook config and `/UPDATE` guard (node test); flag logic (Rust tests) | On a Windows 10/11 x64 build host: `node qa/qa-csp.mjs --out src-tauri/tauri.qa-csp.conf.json`, then `pnpm tauri build --bundles nsis --config src-tauri\tauri.qa.conf.json --config src-tauri\tauri.qa-csp.conf.json` (QA env as in Two apps), install on a clean VM, then the Windows table below | Windows build host and clean VMs |
| macOS | Flag logic (Rust tests) | On a macOS 13+ host with Xcode CLT: `pnpm tauri build --bundles app,dmg --target universal-apple-darwin --config src-tauri/tauri.qa.conf.json --config "$(node qa/qa-csp.mjs)"`, then `codesign -dv` (expect unsigned) and the macOS table below | macOS host and Apple silicon and Intel devices |
| iOS / Android phone | Lifecycle harness: 5 cases pass in the browser tier only (`82e91a59`) | `pnpm qa:native-lifecycle -- --platform ios` / `--platform android` | iOS: macOS host with Xcode and `simctl`, `src-tauri/gen/apple`. Android: SDK, NDK, `adb`, emulator, `/dev/kvm`. And a native driver for the harness |

**Companion sign-in compatibility (desktop and phone; Core acceptance [7663027478](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638#issuecomment-7663027478) of `7a0e60b35`).** Core accepted the sign-in hardening after a read-only review: desktop 46 and phone 22 targeted checks passed, and the negative control failed 22 of 24. These notes apply to every desktop and phone release from `7a0e60b35` on:
- **An approved API origin change needs coordinated app and web sequencing.** Production builds accept only the API origin named in their build profile, compared exactly. If the web app's connect link ever switches `api_base` to a new origin (for example `https://api.gravitre.app`, already defined in `apps/web/lib/public-urls.ts`), every shipped build that doesn't name it refuses every sign-in link. Order: ship desktop and phone builds whose profile names the new origin, wait until they are the supported versions, and only then switch the web connect link. Until then the web app keeps sending the current origin. Changing a hostname is a separate, approved release step and is not part of this note.
- **A one-time re-sign-in may be required.** On the first launch of a build from `7a0e60b35` on, an install whose stored session names an origin the profile doesn't approve is signed out once and asked to sign in again. This covers another `*.gravitre.app` or `*.up.railway.app` host, or localhost in a release build. This is intended. Support copy should expect it.
- **The origin match is exact.** An upper-case host or an explicit `:443` is refused. The web app sends a normalized origin today, so there is no current impact.
- **Not covered by this acceptance, still held:** Driving activation, and native device and server acceptance. CSP (D-2) was decided by the founder on 2026-12-13 and applied afterwards (see "Content security policy" below).

**Signature and notarization evidence (release owner, all NOT RUN).** Windows needs Authenticode signing with `Get-AuthenticodeSignature` showing `Valid`, and the tamper check failing. macOS needs Developer ID signing, notarization and stapling, with `spctl -a -vv` showing "Notarized Developer ID". These rows are filled only from a signed build, never from the Linux QA checks above.

**Uninstall flag on the built Linux QA binary (Front, `d7cdeee1` on the `b8da6233` package).** The script is [`front-006-qa-package/uninstall_flag_check.sh`](front-006-qa-package/uninstall_flag_check.sh). It runs in a no-network namespace with a throwaway gnome-keyring, synthetic secrets and no display:
- With a QA entry and a production entry seeded, `gravitre-desktop-qa --remove-saved-credentials` exits 0 and logs "removed 1 saved credential(s) for app.gravitre.desktop.qa".
  - The QA entry is gone and the production entry is untouched.
  - The marker `~/.local/share/app.gravitre.desktop.qa/uninstalled-keep-data` is written.
  - No window starts.
- A second run exits 0 with "removed 0".
- With no credential store reachable, it exits 1 with "could not remove saved credentials" and still leaves the marker, so the next launch restores nothing.
- This is Linux only, not the Windows uninstaller hook and not macOS.

## Release-owner checkpoint: the public download page (directive 7659434359)

**State today, from the source on `development`:**
- `/download` reads `apps/web/public/desktop/latest.json`: version 0.3.0, `signed: false`, assets from GitHub release `desktop-v0.3.0`.
- It shows the badge "Unsigned early build" and steps for getting past the operating system's warning:
  - Windows: SmartScreen "More info → Run anyway";
  - macOS: "Open" twice, or Privacy & Security → "Open Anyway".
- The app is 0.4.1, and the only 0.4.1 package checked so far is the local, unsigned Linux QA package above.

**Front proposes this. It isn't applied:** the page, the GitHub release, its assets and the feed stay as they are until the release owner decides.

| Stage | When it applies | What the page says |
|---|---|---|
| Early access (now) | Any unsigned build, `signed` not `true` | See the draft copy below. No steps for getting past a warning. Web is the recommended path. |
| Release-ready | Windows signed (`Valid`), macOS notarized and stapled, the installed rows in the results matrix PASS on Windows 10/11 and on Apple silicon and Intel, and the feed moved to the same version in the same release | Normal download buttons, no warning block, the signing statement, and the release notes link |

Draft copy for the early-access stage (tightened per directive 7659608413):

> **Badge:** Early access · not yet signed
>
> **Body:** Gravitre Desktop is in early access. Windows and macOS installers aren't signed yet. Use Gravitre on the web for approvals, assignments, Ask and activity. Signed installers will be listed here when ready.
>
> **Primary button:** Open Gravitre on the web
>
> **Testers (collapsed, link to the release page):** Early-access builds are for people we've asked to test them. Your computer will warn that the app isn't signed, and that warning is correct. Don't change your security settings to install it. If you aren't sure, use the web app.

The copy names only the Web capabilities that have been checked (approvals, assignments, Ask, activity). It claims neither support for every browser nor parity with Desktop.

What changes from today:
- The SmartScreen "Run anyway" and macOS "Open Anyway" steps are removed.
- "Unsigned early build" becomes "Early access · not yet signed".
- Web becomes the primary action.
- Release-ready is reserved for builds with signing, notarization and installed-device evidence.

## What the app does about updates today

- There is **no in-app updater**: no `tauri-plugin-updater`, no `plugins.updater`, no updater key,
  `bundle.createUpdaterArtifacts: false`. The contract test fails if one is added without that decision.
- The app reads its profile's release feed (`<appBase>/desktop/latest.json`, the same file as the web
  `/download` page) and shows "update available" or, below `minimumSupported`, a blocking
  "update required" screen that links to the release page. It never downloads or installs anything.
- **Feed gap:** the feed says 0.3.0 while the app is 0.4.1. A 0.4.1 build reports "current". Moving
  the feed (version, `minimumSupported`, `releaseUrl`, download URLs) is a release step done in the
  same release as the installers, by the release owner. Front doesn't change it.
- An in-app updater needs, in order: a release decision; an updater key pair (private key held by
  the release owner, public key in `tauri.conf.json`); `createUpdaterArtifacts: true`; signed update
  artifacts; and an invalid-signature test. Front implements it only after that decision.

## Two apps: production and QA

| | Production | QA |
|---|---|---|
| Build | `pnpm tauri build` | `pnpm tauri build --config src-tauri/tauri.qa.conf.json --config "$(node qa/qa-csp.mjs)"` with `VITE_GRAVITRE_QA_APP_BASE` and `VITE_GRAVITRE_QA_API_BASE` (https, not production). The second config is the QA content security policy; without it the build keeps the production policy and reaches no QA origin |
| Identifier / name | `app.gravitre.desktop` / Gravitre | `app.gravitre.desktop.qa` / Gravitre QA |
| Callback scheme | `gravitre://` | `gravitre-qa://` |
| Credential store entry | service `app.gravitre.desktop`, account `session` | service `app.gravitre.desktop.qa`, account `session` |
| Release feed | `https://gravitre.app/desktop/latest.json` | `<QA app origin>/desktop/latest.json` |

A package whose build profile doesn't match its identifier shows "This build can't start" and makes
no request. A QA app discards a session stored for other origins without reading its tokens.

## Content security policy (CSP D-2, founder decision 2026-12-13)

- **Production** (`src-tauri/tauri.conf.json` `csp`): `connect-src 'self' https://gravitre.app https://www.gravitre.app https://gravitre-saas-backend-production.up.railway.app`. No localhost and no wildcards. The `*.supabase.co` and `api.github.com` entries were removed too: nothing in the desktop webview connects to them (the updater runs in Rust, which the CSP doesn't govern).
- **`tauri dev`** (`devCsp`): the same, plus `http://localhost:*` and `ws://localhost:*`. Tauri never applies `devCsp` to a built app.
- **QA builds:** `qa/qa-csp.mjs` writes a policy naming exactly the build's two QA origins (https, not production, no credentials in the URL). It refuses to run without them. A QA build made without it keeps the production policy and reaches no QA origin, so it fails closed. The phone uses the same rule (`apps/mobile/qa/qa-csp.mjs`).
- **Tests:** `src/__tests__/csp-profiles.test.ts` (desktop) and `apps/mobile/src/__tests__/csp-profiles.test.ts` (phone).
- **Not yet run:** a desktop package with the narrowed policy. The Linux QA package evidence above (`b8da6233`) predates this change. The next QA package must be built with the QA policy step.

## Prerequisites (all owned by the release owner unless noted)

| Need | Windows | macOS |
|---|---|---|
| Build host | Windows 10/11 x64, Node 20, pnpm, Rust stable (`x86_64-pc-windows-msvc`), WebView2, NSIS/WiX fetched by the Tauri CLI | macOS 13+, Xcode CLT, Node 20, pnpm, Rust stable with `aarch64-apple-darwin` and `x86_64-apple-darwin` |
| Signing | Code-signing certificate (EV or OV) on the host; `bundle.windows.certificateThumbprint` and `timestampUrl` (or a `signCommand`) in a release-only config passed with `--config` | Developer ID Application certificate in the login keychain; `APPLE_SIGNING_IDENTITY` |
| Notarization | — | `APPLE_API_ISSUER`, `APPLE_API_KEY`, `APPLE_API_KEY_PATH` (or `APPLE_ID`, `APPLE_PASSWORD`, `APPLE_TEAM_ID`) |
| Devices | Clean Windows 10 and 11 machines | Clean Apple silicon and Intel Macs on macOS 11+ |
| QA origins (QA app only) | Real https QA web and API origins, and a QA web deploy with `NEXT_PUBLIC_DESKTOP_CALLBACK_SCHEME=gravitre-qa` (release owner / Algo) | same |

Signing material never goes into the repository.

## Windows

```powershell
cd apps\desktop
pnpm install --frozen-lockfile
pnpm test                                   # vitest + node tests
pnpm tauri build --bundles nsis,msi --config <release-only signing config>
# QA: $env:VITE_GRAVITRE_QA_APP_BASE="https://<qa web>"; $env:VITE_GRAVITRE_QA_API_BASE="https://<qa api>"
#     node qa/qa-csp.mjs --out src-tauri/tauri.qa-csp.conf.json
#     pnpm tauri build --bundles nsis,msi --config src-tauri\tauri.qa.conf.json --config src-tauri\tauri.qa-csp.conf.json --config <signing config>
```

Artifacts: `src-tauri\target\release\bundle\nsis\Gravitre_0.4.1_x64-setup.exe` and
`...\bundle\msi\Gravitre_0.4.1_x64_en-US.msi`.

| Step | Command / action | Expected |
|---|---|---|
| Hash | `Get-FileHash -Algorithm SHA256 <file>` | Recorded next to the release |
| Signature | `Get-AuthenticodeSignature <file>` | `Status: Valid`, signer is the release certificate, timestamped |
| Install (per-user NSIS) | Run the `.exe`, or `.\Gravitre_0.4.1_x64-setup.exe /S` | Installs under `%LOCALAPPDATA%\Gravitre`; Start menu entry; `gravitre://` registered |
| Install (MSI) | `msiexec /i Gravitre_0.4.1_x64_en-US.msi /qn /l*v install.log` | Same, per machine |
| First run | Launch; SmartScreen | No "unknown publisher" warning (EV) or the expected reputation prompt (OV); sign in by browser code; session in Credential Manager |
| Update | Install the next version's installer over this one | Same identifier, so the Credential Manager entry and settings stay; app shows the new version |
| Rollback | Install the previous signed installer over the newer one (Tauri NSIS allows downgrade by default; check `bundle.windows.allowDowngrades` in the release config) | Previous version runs; session kept, or sign-in asked; never a broken state |
| Uninstall (NSIS), keep app data | Settings → Apps → Gravitre → Uninstall, leave **Delete the application data** unticked | App and shortcuts removed. **The saved sign-in is removed** (Credential Manager → Windows Credentials → `session.app.gravitre.desktop` is gone). Settings and WebView data under `%APPDATA%` / `%LOCALAPPDATA%\app.gravitre.desktop` stay, so a reinstall keeps preferences and asks for sign-in |
| Uninstall (NSIS), delete app data | Same, with **Delete the application data** ticked | As above, and the app-data folders are removed too |
| Uninstall (NSIS), silent | `"%LOCALAPPDATA%\Gravitre\uninstall.exe" /S` | Saved sign-in removed; app data kept (the checkbox defaults to unticked) |
| Update over this version | Run the next installer | Runs the old uninstaller with `/UPDATE`: the saved sign-in is **kept**, so an update never signs the person out |
| Uninstall (MSI) | `msiexec /x Gravitre_0.4.1_x64_en-US.msi /qn` | App removed. **MSI runs no app hook, so the saved sign-in remains.** Ship NSIS as the Windows download, or run `"<install dir>\gravitre-desktop.exe" --remove-saved-credentials` first (release-owner decision) |
| Tamper check | Change one byte of a copy of the signed `.exe`; run `Get-AuthenticodeSignature` | `HashMismatch`; Windows refuses or warns |

## macOS

```bash
cd apps/desktop
pnpm install --frozen-lockfile
pnpm test
export APPLE_SIGNING_IDENTITY="Developer ID Application: <team> (<TEAMID>)"
export APPLE_API_ISSUER=... APPLE_API_KEY=... APPLE_API_KEY_PATH=...
pnpm tauri build --target aarch64-apple-darwin --bundles app,dmg
pnpm tauri build --target x86_64-apple-darwin --bundles app,dmg
# QA: add VITE_GRAVITRE_QA_APP_BASE / VITE_GRAVITRE_QA_API_BASE, --config src-tauri/tauri.qa.conf.json and --config "$(node qa/qa-csp.mjs)"
```

Artifacts: `src-tauri/target/<target>/release/bundle/dmg/Gravitre_0.4.1_<arch>.dmg` and
`.../bundle/macos/Gravitre.app`.

| Step | Command / action | Expected |
|---|---|---|
| Hash | `shasum -a 256 <dmg>` | Recorded next to the release |
| Signature | `codesign --verify --deep --strict --verbose=2 Gravitre.app` | Valid, Developer ID, hardened runtime |
| Microphone entitlement | `codesign -d --entitlements :- Gravitre.app \| grep audio-input` | `com.apple.security.device.audio-input` present |
| Notarization | `xcrun stapler validate Gravitre.app` and `spctl -a -vvv -t install Gravitre.app` | Stapled; `accepted`, `source=Notarized Developer ID` |
| Install | `hdiutil attach <dmg>`; `cp -R "/Volumes/Gravitre/Gravitre.app" /Applications/`; `hdiutil detach /Volumes/Gravitre` | Opens without a Gatekeeper block; `gravitre://` registered |
| First Voice use | Talk | One microphone prompt; refusal, no mic and busy mic each show their own fix |
| Update | Replace `/Applications/Gravitre.app` with the next version | Keychain item (service `app.gravitre.desktop`, account `session`) and settings stay |
| Rollback | Replace with the previous notarized app | Previous version runs; session kept or sign-in asked |
| Uninstall | Quit; `"/Applications/Gravitre.app/Contents/MacOS/gravitre-desktop" --remove-saved-credentials`; then `rm -rf /Applications/Gravitre.app` | Saved sign-in removed from the Keychain (service `app.gravitre.desktop`, account `session`); app removed. `~/Library/Application Support/app.gravitre.desktop` stays unless deleted by hand. **Dragging the app to the Trash runs no app code, so the Keychain item then remains** (macOS has no uninstaller hook); manual clean-up: `security delete-generic-password -s app.gravitre.desktop -a session` |
| Tamper check | Edit a resource inside a copy of the signed app; `codesign --verify` | Fails; Gatekeeper refuses |

For QA, every command is the same with `Gravitre QA.app` and service `app.gravitre.desktop.qa`.

## Uninstall and saved sign-in (all platforms)

The saved sign-in is the one secret the app keeps: OS credential store, service `app.gravitre.desktop`
(`app.gravitre.desktop.qa` for QA), account `session`. `gravitre-desktop --remove-saved-credentials` deletes this
app identity's entry with the same key the app signs in with, opens no window, exits 0 when removed or absent and 1
when the store can't be reached. It never touches the other identity's entry or other apps' entries.

| Platform | How the sign-in is removed on uninstall | Local app data | Verified here | Still needs a real device |
|---|---|---|---|---|
| Windows (NSIS) | Automatically: `NSIS_HOOK_PREUNINSTALL` runs the flag, skipped on `/UPDATE` | Kept unless **Delete the application data** is ticked | Hook config and update guard (node test); flag logic (Rust tests) | Install → sign in → uninstall both ways → Credential Manager and folders checked; update keeps sign-in |
| Windows (MSI) | Not automatic (no hook) | Kept | — | Decide: drop MSI, or document the manual step |
| macOS | Not automatic: drag-to-Trash runs no app code. Run the flag first (table above) | Kept | Flag logic (Rust tests) | Keychain item removed by the flag on a signed build |
| Linux (deb/AppImage) | Not automatic: package scripts run as root and can't reach the person's keyring. Run the flag first | Kept | **Ran:** disposable HOME + private D-Bus + throwaway gnome-keyring: production entry removed; QA and unrelated entries and `~/.local/share/app.gravitre.desktop` kept; second run exit 0; no keyring reachable → exit 1, no window | — (Linux isn't a launch target) |

### Keep-data uninstall: what survives (directive 7612640353)

What a keep-data uninstall leaves in the app-data folder (the webview's storage), and what the app does with it:

| Stored key | Holds | Credential? | After a keep-data uninstall and reinstall |
|---|---|---|---|
| `gravitre.desktop.prefs` | Theme, zoom, notifications, quiet hours, microphone id, tray | No | Kept and used |
| `gravitre.desktop.session` | Workspace id, environment, API and app origins, expiry, storage generation. Tokens are never written here | No | Cleared at first launch: with no credential entry, nobody is signed in |
| `gravitre.desktop.agent:<workspace>:<env>` | Chosen agent id per workspace | No | **Removed at first launch** when nobody is signed in (as at sign-out) |
| `gravitre.desktop.unconfirmed:<workspace>:<env>[:jobs]` | Approvals and assignment decisions sent but not confirmed: ids and titles of the account's work | No, but account data | **Removed at first launch** when nobody is signed in (as at sign-out). Kept across an update, which stays signed in |
| `gravitre.desktop.signin` | A pending six-character sign-in code and its start time | No (expires after 5 minutes, and only completes with the PKCE verifier held in the running app's memory) | Shown as timed out; can't be completed |

Until the first launch after reinstall, these entries stay in the folder; ticking the delete-data box removes them at
uninstall. The earlier version of this table (at `3e156b8`) left out the unconfirmed-decision entries, which then
survived a reinstall; fixed at the commit below. Ticking **Delete the application data** (NSIS) removes the folder.

**Uninstall versus upgrade (restore boundary).** `--remove-saved-credentials`, which the NSIS uninstaller runs and an
update (`/UPDATE`) doesn't, first leaves a non-secret marker, `<data dir>/<identifier>/uninstalled-keep-data`
(`%APPDATA%` on Windows, `~/Library/Application Support` on macOS, `~/.local/share` on Linux). At the next launch,
before any legacy-token migration, the app reads the marker. If it was there, nothing is restored:
- tokens an older build left in web storage;
- a sign-in attempt still inside its five minutes;
- the session record, unconfirmed decisions and agent choices;
- any credential entry left behind.

Preferences stay. With no marker (an ordinary upgrade), legacy tokens migrate into the credential store and the sign-in
continues. Each identity has its own marker. Deleting the app data removes it too. If the marker can't be written,
the credentials are still removed and the flag exits 1.

**Fail closed when uninstall or cleanup fails.**
- **Marker kept until cleanup succeeds.** The marker is removed only after the cleanup above succeeded, including
  the credential store's delete. If any part fails, nothing is restored, the marker stays, and the next launch repeats
  the cleanup. A failed removal of the marker itself is handled the same way.
- **Unreadable marker.** If the app can't read the marker (no app-data folder, an unreadable path, or something other
  than a file at that path), it restores and migrates nothing for that launch. It also deletes nothing, so an
  ordinary update's sign-in comes back once the marker can be read.
- **Uninstaller hook.** The Windows hook presets the exit code to -1 and clears the error flag before running the
  binary. If the binary can't start, or exits with anything other than 0, the uninstall is never reported as having
  removed the sign-in: the person sees a warning with the Credential Manager steps. A silent uninstall (`/S`) takes
  the default and doesn't block.
- **Unchanged.** Updates and the sibling identity are unaffected.

**Coverage, reported separately**

| | Covered | How | Status |
|---|---|---|---|
| Restore boundary, immediate reinstall | Synthetic legacy tokens and an unexpired sign-in attempt aren't restored after uninstall, and legacy tokens aren't migrated; the marker is cleared only after a successful cleanup; an ordinary upgrade migrates legacy tokens; preferences and the QA identity survive | `uninstall-keep-data.test.ts`; `cargo test --lib secrets` (marker per identity, marker write failure); Linux real binary writes the production marker only | **PASS (local)** |
| Restore boundary, injected failures | Credential delete fails, marker clear fails, marker unreadable (keep-data reinstall and ordinary update), failures in the sibling identity: nothing restored or migrated, marker kept until cleanup succeeds, the next launch completes it, an update's sign-in returns, the other identity is untouched | `uninstall-keep-data.test.ts` (5 failure-injection tests, synthetic); `cargo test --lib secrets` `marker_read_and_clear_failures_fail_closed` | **PASS (local)** |
| Windows uninstaller hook, failure reporting | Exit code preset to -1 and error flag cleared before the binary runs; a start failure or non-zero exit shows a warning (`/SD IDOK` for silent uninstalls); no success wording; the hook compiles with `makensis -WX` 3.09 | `tests/uninstall-hooks.test.mjs` | **PASS (offline)**; installed run **NOT RUN** |
| Production entry point, disposable store | `secrets::handle_removal_flag` (what `run()` calls for `--remove-saved-credentials`) on the store in `apps/desktop/tests/fixtures/keep-data-uninstall.json`: this identity removed, QA and unrelated entries kept, second run exit 0, update/normal launch removes nothing, unreachable store exits 1 | `cargo test --lib secrets` (9 tests) | **PASS (local)** |
| App logic after uninstall, every platform | Reinstall from the entry point's result: nobody signed in; session record, unconfirmed decisions and agent choices removed by default; benign preferences kept; no token on disk; QA identity's credential and data untouched; an update keeps the sign-in and its data | `apps/desktop/src/__tests__/uninstall-keep-data.test.ts` (7 tests, synthetic data, two identities) | **PASS (local)** |
| Linux, real binary | Disposable HOME, private D-Bus, throwaway keyring | Probe above | **PASS (local)**; not a launch target |
| Windows NSIS installer | Hook wired, `/UPDATE` guard, independent of the delete-data checkbox | `tests/uninstall-hooks.test.mjs` (config only) | **PASS (offline)**; installed run **NOT RUN** (device + signing) |
| Windows MSI installer | — | — | **OPEN**: no hook; D4 decision (drop or document) |
| macOS (.app / dmg) | — | — | **NOT RUN** (device + signing); removal is manual (run the flag first) |

## Rendered checks before a build (Front, no device needed)

`apps/desktop/e2e/desktop.spec.ts` renders the real app on a dev-only harness page (`e2e/harness.html`; `vite build` bundles `index.html` only) at the window's minimum size, 960 × 640, in WebKit (macOS WKWebView) and Chromium (Windows WebView2), each in the light and dark theme, with Core answered by the spec. For each of the six views, the approval, assignment and activity details, the reject form, an open conversation and the command bar it checks: nothing past the window's right edge, axe WCAG 2.2 A/AA with no serious or critical finding (after entrance animations finish), no script errors, and no request outside Gravitre's API and gravitre.app. A keyboard test tabs through every view: focus always visible and on screen, no trap. An offline test cuts the network: the window says Offline, an approval made offline is not sent and goes back in the queue, and once back online it is sent exactly once. A reduced-motion test checks that nothing keeps moving on any view.

```
cd apps/desktop
PLAYWRIGHT_BROWSERS_PATH=<pinned browsers: chromium-1228, webkit-2311> npx playwright test -c playwright.config.ts --trace off
```

This is not the packaged app, not Tauri and not a device: it does not replace the Windows and macOS rows below.

## Linux QA package: labelling, update channel, CSP, zero-egress launch (Front, `72a0c59f`)

Local evidence in [`front-006-qa-package/`](front-006-qa-package/result.json). This is not a Windows or macOS result, it is unsigned, and nothing was published.

- **Package.** `Gravitre QA_0.4.1_amd64.deb`, package `gravitre-qa`, sha256 `7e59015649efcefc0419ac24a80b339a80e0a2c22efdcd62e75eac5b2fc1db80`. Window title and desktop entry read "Gravitre QA". It registers only `gravitre-qa://`. It shares no file with the production `gravitre` package, so the two install side by side. No updater artifacts were produced.
- **Declared update channel.** `https://qa-web.gravitre.app/desktop/latest.json`, from the QA app origin baked in at build time. The app reads it only once signed in (the shell, and Settings → Check for updates). It is not contacted signed out, and this check never contacted it.
- **Shipped CSP.** The binary carries the production `connect-src` unchanged. This confirms Integration's finding from the built package. Superseded by CSP D-2 (2026-12-13): QA builds now get their own policy from `qa/qa-csp.mjs`, and the production policy no longer has wildcards.
- **Launch.** `unshare -rn ./launch_zero_egress.sh <out> <binary>` starts the app signed out under Xvfb. Loopback is the only network, and a logging proxy answers 403. In three runs of 30 s each: 0 internet sockets, 0 DNS queries, 0 proxy requests. Data lands in `~/.local/share/app.gravitre.desktop.qa`. A stand-in binary run through the same harness shows that the harness does catch proxied and direct requests.
- **Not run.** The signed-in update request needs a QA session (Integration's lane). Windows and macOS need the hosts, signing and devices in Prerequisites above.

## M2-17: what the signed desktop check needs (2026-12-28, BLOCKED)

**Systems.** Windows 10 x64, Windows 11 x64, macOS on Apple silicon and macOS on Intel, as in the release-ready rule above. The owner confirms them. Linux is not a launch target.

**Two signed packages per system.** Row 7 updates one signed version to the next, so one package is not enough:

| Package | Version | Built from | Exists |
|---|---|---|---|
| First signed version | Not 0.4.1. That number is already published, unsigned, from `e3bb18ad`, and 92 desktop files have changed since | The M2 candidate | No |
| Next signed version | One higher | The same commit, with only the version changed in the release config | No |

**Checked on 2026-12-28.** The published Windows installers `Gravitre_0.4.0_x64-setup.exe` and `Gravitre_0.4.1_x64-setup.exe` have no signature in them. `desktop-tauri.yml` passes no signing details, so every build it makes is unsigned. It also publishes a release, so it must not be used for this check. The macOS packages were not opened.

**An update here means installing the next version over the first.** The app has no built-in updater.

**Missing, exactly:** a Windows code-signing certificate; an Apple Developer ID certificate and notarization login; a Windows and a macOS build computer that hold them; four clean machines; one named tester; and, for sign-in, https web and API test addresses for the candidate.

**Record for each system:**

| System | Tester | Exact OS version | First version and SHA-256 | Next version and SHA-256 | Commit | Install | Still signed in after the update | Result |
|---|---|---|---|---|---|---|---|---|
| Windows 10 x64 | | | | | | | | **BLOCKED** |
| Windows 11 x64 | | | | | | | | **BLOCKED** |
| macOS, Apple silicon | | | | | | | | **BLOCKED** |
| macOS, Intel | | | | | | | | **BLOCKED** |

## Results matrix (fill when run; everything NOT RUN today)

| # | Case | Windows 10 | Windows 11 | macOS Apple silicon | macOS Intel |
|---|---|---|---|---|---|
| 1 | Signed build + hash recorded | NOT RUN — signing certificate | NOT RUN | NOT RUN — Developer ID | NOT RUN |
| 2 | Notarized and stapled | — | — | NOT RUN — notarization credentials | NOT RUN |
| 3 | Fresh install + first run, no OS warning | NOT RUN — clean device | NOT RUN | NOT RUN | NOT RUN |
| 4 | Sign in, token in OS store | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| 5 | Microphone prompt and the four failure fixes | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| 6 | Deep link while running and while closed | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| 7 | Update over the previous version keeps session | NOT RUN — two signed versions | NOT RUN | NOT RUN | NOT RUN |
| 8 | Rollback to the previous version | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| 9 | Uninstall removes the saved sign-in; app data kept or deleted per choice; update keeps sign-in | NOT RUN — signed NSIS build | NOT RUN | NOT RUN — run the flag, then remove | NOT RUN |
| 10 | Tampered installer refused | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
| 11 | QA and production side by side; each refuses the other's link; no shared session | NOT RUN — real QA origins | NOT RUN | NOT RUN | NOT RUN |
| 12 | QA package built without the QA profile shows "This build can't start", zero requests | NOT RUN on device (unit-tested) | NOT RUN | NOT RUN | NOT RUN |

Row 12, packaged binary on Linux (not a launch target, not a device; it does not fill the columns above). Run 2026-12-12 on `development` `df542f021`. The binary was the real unsigned release `gravitre-desktop-qa` (sha256 `cb9845b3…74fe4`), built with `pnpm tauri build --no-bundle --config src-tauri/tauri.qa.conf.json` and both `VITE_GRAVITRE_QA_*` variables unset. It ran under Xvfb in a private network namespace (loopback only), with a disposable HOME and `strace -f -e connect,sendto`. **PASS (local, Linux packaged binary):**
- The window showed only "This build can't start · This QA build has no QA Gravitre origin set, so it won't sign in anywhere."
- There were zero IPv4/IPv6 `connect` calls, DNS included. The only connections were local Unix sockets (X server, D-Bus).
- Under `~/.local/share/app.gravitre.desktop.qa` only WebKit's empty salt and HSTS files were created. There was no web storage, no session record, and nothing under the production identifier.
