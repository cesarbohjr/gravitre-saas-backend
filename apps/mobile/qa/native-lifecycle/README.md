# Native sign-in lifecycle qualification (QA builds only)

`scenarios.ts` defines five cases on Core's existing companion handoff contract:

1. **Cold callback after restart.** Start sign-in, end the app's process, then open the app cold from the sign-in link.
2. **One-time redemption.** Copies of the link, opened warm or cold, call Core no more.
3. **Sign-out, then relaunch.** After both, the app is signed out with nothing in secure storage.
4. **Interrupted or expired sign-in, then recovery.** The person starts sign-in, the process ends while the browser is open, and they come back after the 5-minute limit (`advanceClock`). The app is not waiting any more: it says the sign-in ended and offers to start again, with nothing stored and no call to Core. A late link for the abandoned sign-in is not redeemed. A handoff Core has already expired (410) is asked for once, never retried, and ends the same way. Starting again then signs in with exactly one more redemption, on the build's own origins.
5. **QA/production separation.** A production `gravitre://` link is ignored. A QA link that names production origins can't point the app at production.

The cases run against any `LifecycleHost`:

- **Browser tier.** `src/__tests__/native-lifecycle-harness.test.tsx` runs the real App in jsdom, with a simulated process restart. This is browser evidence, not native evidence.
- **Native drivers.** iOS simulator or Android emulator. None exists yet, because no native runner has been attached to qualify one.

A native driver implements `advanceClock` by moving the simulator or emulator clock (for example `adb shell date` on a rooted emulator image, or the host clock for the iOS simulator) and putting it back afterwards.

## Run

```
VITE_GRAVITRE_PROFILE=qa \
VITE_GRAVITRE_QA_APP_BASE=https://<qa web> VITE_GRAVITRE_QA_API_BASE=https://<qa api> \
pnpm qa:native-lifecycle -- --platform ios|android|all [--out report.json]
```

- **Profile check.** The runner refuses anything that isn't a QA profile on non-production origins (exit 3).
- **Prerequisite check.** It checks each platform's native prerequisites. Anything missing is reported as **blocked**, by name. A platform is never reported as passed without a native run. Exit 2 means blocked, 1 means failed, and 0 means every requested platform passed natively.
- **Report contents.** Only statuses, check names, counts and origins. No token, refresh token or verifier.

## Prerequisites for each platform

| Platform | Needs |
|---|---|
| iOS | A macOS host with Xcode and `simctl`, the Rust `aarch64-apple-ios-sim` target, and `src-tauri/gen/apple` (`pnpm ios:init` on the runner, which also puts Gravitre's icons in) |
| Android | Android SDK (`ANDROID_HOME`), NDK (`NDK_HOME`), `adb`, emulator with hardware acceleration (`/dev/kvm` on Linux), the Rust `aarch64-linux-android` target, and the tracked Android project `src-tauri/gen/android`, which builds either identity. When switching identity against a shared Rust build cache, run `cargo clean -p tauri -p wry --target <rust target>` first; Gradle stops with that instruction otherwise |

`qa/` is never part of a phone build. `src/__tests__/qa-harness-isolation.test.ts` fails if shipped source imports it.
