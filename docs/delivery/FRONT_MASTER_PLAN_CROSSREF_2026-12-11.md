# Front: Master Plan cross-reference — 2026-12-11

**Source of the requirements:** `docs/delivery/GRAVITRE_MASTER_PLAN.md`, latest version `ea58b3642` (2026-12-09), which is on branch `feat/master-qa-tranche27-orchestration`.

**The current Master Plan is not on `development` or `main`.** `development` has no copy of it. → Algo: land it, or name the canonical copy.

**What was checked:**
- The Front section ("Front — fourth track", FRONT-001 to FRONT-007).
- Step 10 of the implementation sequence.
- The two FRONT-007 addenda: Driving Voice Mode, and CarPlay / Android Auto.

**Evidence source:** `development` at `f35bb6cae`. Detail is in `FRONT_MASTER_PLAN_STATUS.md` and the documents it links.

**Statuses:** Complete, In Progress, Blocked, Not Started. Nothing below is CERTIFIED in the Master Plan's vocabulary. "Done locally" means the code is on `development` and passes the local checks (fixtures, pinned browsers). It does not mean hosted, device or integrated evidence exists.

**Launch scope (step 10 of the plan):**
- Before launch: web (FRONT-005) and signed, packaged Windows and macOS desktop (FRONT-006), certified on the integrated baseline, with FRONT-001 to FRONT-004 as the acceptance frame.
- After launch: FRONT-007, including Driving Voice Mode.

---

## FRONT-001 — Creative direction and design quality · **Blocked** (waiting on a reviewer)

| Requirement | Where it stands |
|---|---|
| Use the approved UI, tokens and prior audits as the baseline | Done locally. The brand check passes on every commit, and the audit covers 96 route × persona × viewport combinations |
| Review hierarchy, composition, controls, whitespace, typography, graphics, icons, charts, states, accessibility, responsive layouts | Done locally for contrast, focus, reflow and states (`FRONT_001_CONTRAST_COMPARISONS.md`, axe, keyboard and reflow specs) |
| Targeted improvements with annotated comparisons or prototypes | Done: annotated comparisons, and the phone mock `apps/mobile/design/phone-native-mock.html` |
| **Explicit review** | **Not done.** No design owner has reviewed against the approved baseline. → product/design owner |

## FRONT-002 — Capability-to-experience traceability · **In Progress**

| Requirement | Where it stands |
|---|---|
| Map Chat, Voice, Agents, Plays, Nexus, connectors, approvals, outcomes, reporting, billing, MSP, enterprise federation to routes, roles, gates, states, claims and tests | Done for web, desktop and phone (`FRONT_002_CAPABILITY_MAP.md`). The phone's Dec 10 screens, Face ID and the theme picker still need rows (Front, next) |
| Distinguish implemented, partial, gated, unsupported and certified | Done, except the "certified" column: it needs hosted and installed runs (release owner) |

## FRONT-003 — Persona journeys · **Blocked** (hosted accounts and human sessions)

| Requirement | Where it stands |
|---|---|
| Reuse audits, crawler and suites | Done |
| Onboarding, key tasks, billing, tenant switching, federation, governed actions, outcome comprehension for SMB, MSP and enterprise | Done locally against fixtures: the journey suite has 181 passed on pinned Chromium, and 62 passed each on Firefox and WebKit |
| Track discoverability, errors, recovery, time, comprehension | Error, recovery and truthful-state cases: done. Time and comprehension need people: the matrix is preregistered in `FRONT_QA_MATRICES.md` and **NOT RUN** |
| Playwright + accessibility + visual regression + performance | Done locally (axe WCAG 2.2, reviewed Chromium baselines, paired performance spec) |
| **Human usability evidence** | **Not done.** → QA / founder: participants and sessions |
| Hosted sign-in for each role | **Not done.** → release owner: test accounts (`front-port/front-q-1432900/ROLE-MATRIX.md`) |

## FRONT-004 — Integrated creative and product acceptance · **In Progress**

| Requirement | Where it stands |
|---|---|
| Exact-build, role-aware end-to-end evidence on all required surfaces | Exact web candidate `9ff219665` built and smoke-tested. **Not done:** the integrated tree with joined captures → Algo; hosted runs → release owner |
| Feature map, approved visual baseline, preregistered usability thresholds | Map: done. Baselines: Chromium reviewed, Firefox and WebKit need review. Thresholds: preregistered, not run |
| Accessibility, billing, permissions, tenant isolation, truthful states, no performance regression | Done locally: 402/billing, admin fail-closed, workspace pinning, held outcomes, paired performance |
| Open findings with owners and dispositions | Done: findings record and acceptance ledgers under `docs/delivery/front-port/` |

## FRONT-005 — Web browser app · **In Progress** (pre-launch)

| Requirement | Where it stands |
|---|---|
| Critical journeys across supported engines | Done locally: Chromium, Firefox and WebKit functional journeys pass |
| Screen sizes and responsive / mobile web | Done locally: viewport audit, reflow at doubled text, 320 px |
| Navigation, session continuity, role and billing states | Done locally: same-tab, cross-tab, environment switches and late 402 |
| Accessibility | axe and keyboard: done. **Screen readers (VoiceOver, NVDA): not run** → QA |
| Measured web performance | Paired local check: done. **Hosted Web Vitals: not run** → QA / release owner |
| Visual baselines on Firefox and WebKit | **Not reviewed.** → QA. Front does not create baselines |
| Certify | Waits on the integrated baseline (Algo) and the items above |

## FRONT-006 — Desktop app · **Blocked** (signing, devices) (pre-launch)

| Requirement | Where it stands |
|---|---|
| Installable Windows and macOS builds | Unsigned local builds only. **Signing certificate, notarization: not available** → release owner |
| Linux per existing scope | Unsigned `.deb` built, identity check only |
| Signing, install/update | An update notice driven by the version feed is built and tested. **The signed updater waits for signing keys and a release decision; no real install/update run** → release owner |
| Secure session binding and logout | Done: S256 handoff, OS keychain, revoke on Core, QA profile refuses a mismatched build |
| Deep links | Done, following the build profile's scheme |
| Tray and shortcut | Built and mapped. **On a real Windows or macOS machine: not run** |
| Voice and device permissions | Done: macOS microphone entitlement, unplugged-microphone guidance |
| Approvals and notifications, recovery | Done: offline queue, approval recovery, held decisions |
| Real Windows/macOS devices | **Not run.** → release owner (`FRONT_006_DESKTOP_RUNBOOK.md` is the script) |
| Open product decision | Uninstall leaves the Credential Manager entry and WebView data → founder: remove on uninstall or not |

## FRONT-007 — Mobile app (after launch) · **Blocked** for release; building continues

| Requirement | Where it stands |
|---|---|
| Inventory before choosing an approach | Done (Tauri 2, sharing the desktop libraries) |
| Installable iOS and Android, distinct from responsive web | **Neither native project has been generated.** The app and its Rust side build and test on Linux. iOS needs a Mac with Xcode; Android needs the Android SDK, whose host (`dl.google.com`) is blocked here → environment access |
| Shared APIs and brand | Done: Core's APIs, native iOS/Android design slices 1–6, Dec 10 screens, splash |
| Secure sign-in and session storage | iOS done (S256 handoff, Keychain, revoke on sign-out). **Android Keystore: not done** (needs the SDK) |
| Device permissions | Microphone: iOS done. Face ID: done (`9cfd80bc0`). **Android `RECORD_AUDIO`: not done** (SDK) |
| Background, foreground, interruptions | Resume and sign-out-during-refresh tests: done. Talk stops in the background, on purpose. Native interruption and route-change handling for Driving (D5): built behind the gate (`4940b7b9a`); **native compile and device runs: not run** |
| Mobile voice | Talk (tap to talk): done. Hands-free: see Driving below |
| Push and approvals where authorized | Approvals, with Face ID before Approve: done. **Push notifications: not started.** Settings shows "Soon". They need a Core push contract and authorization |
| Deep links | Sign-in callback: done. Links into an approval or assignment: **done locally** (`51b40e03`, 2026-12-12), the desktop's `gravitre://open` format and rules; device run is checklist F5 |
| Unreliable networks | Done locally: offline blocks decisions, unknown outcomes are held, nothing is retried blindly |
| Distribution readiness on actual devices | **Not run.** → release owner: devices, signing, TestFlight / Play Console (D8, D9) |
| Scope unsupported or gated capabilities explicitly | Done: "Soon" rows, Driving gated, A1 recorded as having no eligible category |

### FRONT-007 Driving Voice Mode (first mobile release)

| Requirement | Where it stands |
|---|---|
| Start, conduct, interrupt and end voice-only, without the screen | Screens (layout), state mapping and the session client for Voice's socket: done behind the gate. **Activation: blocked** until the server enforces waiting-only approvals (Voice + Core) and the token transport is agreed |
| Vehicle audio routing (Bluetooth, CarPlay audio) | Native audio-session plugin (D4) built behind the gate (`4940b7b9a`); page side tested here. **Native compile and car runs: not run** (Mac / Android SDK, release owner) |
| Auto-save to existing history, with date/time, title, resume | Client done (Core conversations). The `"mobile"` origin waits for Core's migration and release. Spoken-turn persistence: Core to confirm |
| Resume across surfaces | "Continue by talking": done. Voice "resume my last one": needs Voice, Core and Nexus (D3) |
| Optional transcript, summary and follow-ups when parked | Transcript: the history already shows it. **Summary and follow-ups: not started.** Needs a Nexus or Core field |
| **Disclose auto-saving, consent, retention/deletion/export** | Disclosure and consent screen built behind the gate (`6813f40b2`). It shows only Core's answer about what is kept and keeps Driving off without it. Retention, deletion and export, and a Core consent record → **Core** |
| No raw audio or proprietary content silently stored | Front stores none. Server side → Core to confirm |
| Real iOS/Android device and car-audio tests | **Not run** → release owner (D8) |
| Locked phone | **Blocked: founder and security decision** (D6: audio background mode, Keychain after-first-unlock) |

### FRONT-007 CarPlay and Android Auto (conditional)

| Requirement | Where it stands |
|---|---|
| Investigate eligibility; do not misclassify | Done: `FRONT_007_DRIVING_AND_AUTOMOTIVE.md`, citing Apple's and Google's documents |
| CarPlay | An eligible category exists (voice-based conversation, iOS 26.4). Design and scene data: done. **Native scene: not started** (phase 3, after D1, D4, D5, D6). **Entitlement request** → release owner |
| Android Auto | No eligible category today: recorded, design kept. The phone-based experience continues as the plan says |

---

## What Front can still do now, without anyone

1. ~~Add FRONT-002 map rows for the phone's Dec 10 screens, Face ID and the theme picker.~~ Done 2026-12-12 in the phone capability table of `FRONT_MASTER_PLAN_STATUS.md` (local evidence only).
2. ~~Phone deep links into an approval or assignment (`gravitre://`), following the desktop's link rules.~~ Done locally, `51b40e03` (2026-12-12).
3. ~~Driving disclosure and consent screen (auto-saving, what is kept), behind the gate. The wording is checked against Core's answer on retention.~~ Built locally behind the gate, `6813f40b2` (2026-12-12). Everything about what Gravitre keeps comes from Core's answer (`DrivingPolicy`, field names proposed by Front for Core to confirm). Without that answer the screen keeps Driving mode off.
4. ~~Native audio-session plugin (D4/D5), built and unit-tested to the extent possible without a device.~~ Built behind the gate, `4940b7b9a` (2026-12-12). The page side and the Rust crate are tested; the Swift and Kotlin code still has to be compiled on a Mac or with the Android SDK, then device runs (checklist F7).

## What Front needs from others

| Need | From | Unblocks |
|---|---|---|
| Network access to `dl.google.com` (Android SDK) for this environment | Founder (approve an environment change) | Android project, Keystore, `RECORD_AUDIO` |
| A Mac with Xcode, or real phones, attached to a session | Founder / release owner | Generating the iOS project, simulator and device runs, Face ID on hardware |
| D6 locked-phone decision | Founder + security | Driving with the phone locked; CarPlay |
| Design review against the approved baseline | Product/design owner | FRONT-001 |
| Review of Firefox and WebKit visual baselines | QA | FRONT-005 |
| Hosted test accounts per role; hosted Web Vitals; screen-reader runs; human usability sessions | Release owner / QA | FRONT-003, FRONT-004, FRONT-005 |
| Signing certificates, notarization, updater key, Windows/macOS machines | Release owner | FRONT-006 |
| Uninstall-cleanup decision | Founder | FRONT-006 |
| `"mobile"` origin live; spoken-turn persistence; waiting-only approvals; latest-conversation selection; token transport; retention/deletion/export; push contract | Core (+ Voice) | FRONT-007 D2, D3, D7, activation, push |
| Hands-free frame confirmation, Driving wording, recovery after network loss | Voice | D1, D5 |
| Spoken recap, driver-safe answers, summary/follow-ups field | Nexus | D3, parked review |
| Integrated regression and joined captures; land the Master Plan and the cross-spawn pin | Algo | FRONT-004, FRONT-007 |
| CarPlay entitlement request; TestFlight / Play Console | Release owner, at the authorized stage | C1, D9 |
