# Front Master Plan status (repository mirror)

Updated 2026-12-09. Owner of this file: Front engineering.

This is a mirror kept in the repository so that every status points at a commit and a log. The authoritative checklist is the Master Plan Command Centre, which can't be reached from the engineering container. Algo reconciles the two.

Certification still goes through the 12 QA gates, and E01–E24 traceability is unchanged. This file adds no new criteria and no certification of its own. Local results here are not M1, M2, M3 or release certification. `main` has not been changed and nothing has been deployed.

Statuses: **Complete**, **In Progress**, **Blocked** or **Not Started**. An item is Complete only when its acceptance evidence exists, not because code was pushed.

## Summary

| Item | Status | What's done (evidence) | What's left, and who owns it |
|---|---|---|---|
| FRONT-001 Creative direction and design quality | **Blocked** | Audit of 96 route × persona × viewport combinations; contrast comparisons in `FRONT_001_CONTRAST_COMPARISONS.md`. Reviewed Chromium screenshot baselines are in the journey suite. | An explicit design review against the approved baseline → **product/design owner** |
| FRONT-002 Capability traceability | **In Progress** | Map in `FRONT_002_CAPABILITY_MAP.md`. Mobile rows are added below. | The "hosted" and "installed" columns need hosted and installed runs → **release owner** |
| FRONT-003 Persona journeys | **Blocked** | SMB, MSP and enterprise journeys pass locally against fixtures (see FRONT-005). | Hosted sign-in for each role (`front-port/front-q-1432900/ROLE-MATRIX.md`) → **release owner** |
| FRONT-004 Integrated acceptance | **In Progress** | Build, smoke and suite on the exact candidate `9ff219665` (below). | Joined captures on the integrated tree → **Algo**; hosted evidence → **release owner** |
| FRONT-005 Web browser app | **In Progress** | Chromium: suite passes on the exact candidate. Firefox and WebKit: every functional, accessibility (axe) and safeguard journey passes; see the engine table. | Firefox/WebKit screenshot baselines need a reviewer (not replaced by Front); screen readers and hosted Web Vitals → **QA** |
| FRONT-006 Desktop | **Blocked** | QA profile, audio entitlement, hardened runtime; local unsigned build; tests in `FRONT_006_DESKTOP_RUNBOOK.md`. | Signing certificate, notarization, updater key, QA origins, devices → **release owner** (`front-port/front-q-1432900/DESKTOP-DISTRIBUTION-MATRIX.md`) |
| FRONT-007 Mobile | **Blocked** | Slices 1–5, the Front-owned session handling, and the phone's cutover to Core's published S256 handoff (`e295cdf65`) on `development` (below; `FRONT_007_SESSION_CONTRACT.md`). | Integrated regression on the reconciled commit (**Algo**). iOS and Android lifecycle acceptance on a device or simulator (**release owner**). Android Keystore storage and the Android project (`RECORD_AUDIO`), both needing the Android SDK (Front). Activity unavailable (503, Core `8ac6b7034`) handled in both apps. **Driving Voice Mode and automotive (directive 2026-12-10)** are registered as FRONT-007.D1–D10, C1 (CarPlay) and A1 (Android Auto) in `FRONT_007_DRIVING_AND_AUTOMOTIVE.md`, each with owner, dependencies and evidence. D6, the locked phone, needs a founder and security decision. CarPlay has an eligible category (entitlement `com.apple.developer.carplay-voice-based-conversation`, iOS 26.4). Android Auto has none today. |

## Evidence

### Exact web candidate (FRONT-004, FRONT-005)

Commit `9ff219665` (Next 16.4.5), tree `33f7d021…`, on `development`.

- `next build`: exit 0, `BUILD_ID` `Rjr_Wx0RcCFiZjAbjL_Mp`, 430/430 pages. Peak memory about 2.1 GB RSS during TypeScript; a runner needs at least 4 GB.
- `next start` smoke: `/mobile/connect` 200; `/plays` logged out 307 to login.
- `/mobile/connect` vitest: 5/5.
- Front journey suite, Chromium 1228 (the pinned build): 179 passed, 51 skipped, 0 failed.
- The web tree matches `0505d1604`, where typecheck passed, lint had 0 errors, vitest had 2,588 passed and 5 skipped, and the guard scripts passed.

### Browser engines (FRONT-005)

Run on `e68ba3345` against `next build` + `next start`, with the pinned Playwright browsers.

| Engine | Functional journeys | Screenshot comparisons | Status |
|---|---|---|---|
| Chromium 1228 | Pass | Pass against the reviewed baselines | PASS (local, fixtures) |
| Firefox 1532 | 62 passed, 0 failed | 8 of 8 fail with "A snapshot doesn't exist": no Firefox baselines exist, so nothing was compared | Functional PASS (local, fixtures); visual **OPEN** — needs reviewed Firefox baselines |
| WebKit 2311 | 62 passed, 0 failed | 8 of 8 fail with "A snapshot doesn't exist": no WebKit baselines exist | Functional PASS (local, fixtures); visual **OPEN** — needs reviewed WebKit baselines |

The whole run: 124 passed, 16 failed (all of them the missing baselines above), 90 skipped by the engine split, 7.6 minutes. Log: `cycle-logs/engines.log` in the engineering scratchpad.

Front did not create or replace any baseline. The reviewed Chromium baselines are unchanged.

**Baseline browser guard (2026-12-10, `2ea299fff`).** The reviewed baselines are only comparable on the browser they were reviewed on, now recorded in `e2e/front-journey/__screenshots__/BROWSER.json` (Chromium 149.0.7827.55, build 1228, Playwright 1.61.1). The visual spec has one check per project that fails with the reason when the running browser differs. The pixel comparisons are then skipped, so the run stays red without 16 failures that look like UI regressions. Found while checking yesterday's ENOSPC rerun: on the machine's Chrome for Testing 158 all 16 pages differed by 2–4% of pixels, while on 149 they matched.

| Run on `development` `77d29ed71` + guard | Result |
|---|---|
| Pinned Chromium 149 (build 1228), visual spec | 18 passed (16 pages + 2 guard checks) |
| Machine Chromium 158, visual spec | 2 failed (guard, with the reason), 16 skipped |
| Manifest set to the wrong version, pinned browser | 2 failed, 16 skipped (the guard can't be bypassed by a mismatch) |
| Firefox 151 and WebKit 26.5, visual spec | 2 failed ("No baselines were reviewed on firefox/webkit"), 16 skipped |
| Full journey, pinned Chromium | 181 passed, 0 failed, 51 skipped (the same 51 by-design skips) |

### FRONT-007 mobile slices on `development`

| Slice | Commit | Checks |
|---|---|---|
| 1–2: phone sign-in, secure session, approvals | `da928a0db` | vitest 30; mutations caught; `cargo test` 2 |
| 3: Assignments with the same decision rules | `420e671e8` | vitest 47; 10 mutations caught; `tsc -b`, `vite build` |
| 4: workspace switching from Core's list | `f39576085` | vitest 55; 5 mutations caught; `tsc -b`, `vite build` |
| Session handling (refresh, expiry, sign-out, origins) | `86f20258c` | vitest 63; 5 mutations caught |
| QA profile (isolated from production) | `0a7537789` | vitest 70; cargo 3; 5 mutations caught |
| 5: Activity (read-only, safe links) | `d873a94d5` | vitest 76; 5 mutations caught; `tsc -b`, `vite build` |
| Desktop Activity: mapping, filters, safe link, A→B isolation | `78f7e88ba` | desktop vitest 114; 2 mutations caught |
| Regression: resume after expiry (one refresh), sign-out during an in-flight refresh | `fd2bd74d9` (local `6dc1d3ffe` was never pushed and was rebased onto Core's `b4e05bfc1`; `e295cdf65` is Core's change, not Front's) | phone vitest 78; 2 mutations caught |
| Callback cutover to Core's S256 handoff (web `/mobile/connect` + phone); no token in the link | `8223da7a0` | phone vitest 88, cargo 3, web vitest 2591 passed / 5 skipped; 9 mutations caught |
| Desktop callback cutover to the same handoff (web `/desktop/connect` + desktop app; verifier in memory only); token links refused by both apps; shared protocol in `apps/desktop/src/lib/handoff.ts` | `604c1c22d` | desktop vitest 119, node 11; web vitest 2595 passed / 5 skipped; phone 88; 11 mutations caught |
| Server-side sign-out: both apps ask Core once (`/api/auth/companion-logout`) to revoke the device session, after it is gone locally; sign-out never waits on Core | `24858d22b` | desktop vitest 120, phone 89; 6 mutations caught |
| Activity unavailable (Core's 503, `8ac6b7034`): both apps show it as unavailable, never as an empty feed; a failed refresh keeps the last list and says so (desktop no longer shows the error and "Loading…" together) | `c6c67c07f` | desktop vitest 121, phone 90; 4 mutations caught |
| 6: Ask (Nexus): conversations, ask with a streamed answer, pending approval links to Approvals, uncertain send never resent, late answers dropped after a workspace switch; no `surface` sent (Core has no `"mobile"` value) | `104fb83de` | phone vitest 98, desktop 121, node 11; 7 mutations caught |
| Ask fix: `104fb83de` still sent `surface: "desktop"` on `/api/assistant/chat`; the phone now sends none there either (desktop unchanged, spoken stays `voice`) | `59debab39` | phone vitest 99, desktop 121, node 11; 3 mutations caught |
| 7: Talk (Voice) in the Ask tab: status, record, hear, ask as a spoken turn, write and speak the answer; offline sends nothing; no answer never resent; turn ends on leave, switch or sign-out; background drops the recording. iOS microphone description, CSP `media-src blob:`. Also: phone screens no longer re-read Core on every app render (`stillCurrent` stable per workspace) | `77d29ed71` | phone vitest 112, cargo 3; 12 mutations caught, 1 equivalent survivor recorded |
| Phone rendered in real engines (WebKit as iPhone 13, Chromium as Pixel 7) on a dev-only harness with Core answered by the spec: all four tabs and Talk pass axe WCAG 2.2 A/AA (no serious/critical), no sideways scroll, every button at least 44 px, no script errors, no request outside the signed-in API. It found and fixed three defects: Ask conversation rows had the browser's grey button background (contrast) and were under the minimum target size, and the Type/Talk switch was 36 px tall | `7f2efd023` | 2 passed (pinned WebKit 2311, Chromium 1228); each of the four checks shown to fail on a planted fault; phone vitest 112, `tsc -b`, `vite build` (harness not in `dist`) |
| Phone rendered checks extended to detail views and sign-in: approval detail and its reject form, assignment detail, activity detail, an open conversation, sign-in and sign-in waiting for the code. Zero axe findings at any impact on every screen in both engines; sign-in makes no API request | `bad507975` | 6 passed (pinned WebKit 2311, Chromium 1228); planted faults caught: unlabelled reject reason (axe `label`), a 20 px link |
| Reading Core's `"mobile"` conversation origin (Core `5a254420d`): the shared client keeps it and desktop Ask labels it "Phone" / "Started on a phone". The phone still sends no surface; it opts in only after Core's migration is applied and the API is released (Core's order: migration, API, phone opt-in) | `8ab6055f6` | Desktop 122 vitest, phone 113 vitest; mutations caught: `mobile` dropped from the client parser (both apps' tests fail), the desktop label removed. Opt-in: Not Started, waiting on the release owner |
| Desktop Ask's empty list said conversations come from "the web, desktop and extension"; phone conversations already appear there, so it now names the phone too | `0f0926802` | Desktop 123 vitest; removing the phone from the copy fails the new test |
| Phone reflow at 320 CSS px (iPhone SE) and at doubled text size. Two defects found: the four-column tab grid scrolled the page 13 px sideways at 320 px ("Assignments" wider than a quarter of the screen); at 200% text the workspace picker ran 11 px past the edge. Tabs are now a row sized to their labels that wraps only when text is very large; the workspace row wraps the picker under its label | `cbd0f11f1` | Phone rendered 12 passed (iPhone 13 WebKit, Pixel 7 Chromium, iPhone SE WebKit, pinned engines), 113 vitest, tsc, build. Failing first: the old tab grid fails at 320 px, the old header fails at 320 px with 200% text |
| Desktop rendered checks (new): the six views at the minimum window, 960 × 640, in WebKit and Chromium (`apps/desktop/e2e/desktop.spec.ts`, runbook). Three defects found and fixed: Home's Ask button sat 7 px past the window edge, clipped (the composer row now wraps its controls); the collapsed rail's sync dot had an `aria-label` with no role (`role="img"`); white on the light theme's action green `#0b8a5c` was 4.37:1 on Approve (now `#087a51`, the web app's `--g-brand`). Webview zoom is off in Tauri, so no CSS-zoom case applies | `f891d4588` | 2 passed (pinned WebKit 2311, Chromium 1228); desktop 123 vitest + node 11, tsc, build. Reverting each fix fails the spec (Home edge, Ask axe `aria-prohibited-attr`, Approvals axe `color-contrast`). Not the packaged app or a device: FRONT-006 stays Blocked |
| Desktop rendered checks extended: dark theme (the app follows the system setting; the spec asserts the theme really applied) and a second test for approval detail and its reject form, assignment detail, activity detail, an open conversation and the command bar. One defect: in the dark theme the filled Reject button was white on `#e07272`, 3.07:1; it now uses a new `--ondg` token (dark ink in dark mode, white in light, like `--onbr` for the green) | `04002d7e6` | 8 passed (WebKit and Chromium × light and dark, pinned engines); the dark runs failed on the old colour. Desktop 123 vitest + node 11, tsc, build |
| Desktop keyboard: a rendered test tabs through all six views in both engines and themes. Every stop must show focus (on itself or its field container), stay on screen, and Tab must come back round (no trap). No trap was found. One defect: the conversation search and the Ask text boxes showed no usable focus (the input's outline is off, and `.field:focus` sat on a label that never takes focus); `.field` and `.composer` now show a 2 px brand-green ring on `:focus-within`, which also covers the reject-reason boxes | `6512e47be` | 12 passed (3 tests × WebKit/Chromium × light/dark, pinned); the keyboard test fails on the old CSS. Desktop 123 vitest + node 11, tsc, build |
| Web keyboard (FRONT-005): new `e2e/front-journey/keyboard-focus.spec.ts` tabs through the 16 axe fixture pages (SMB, MSP, enterprise). Every stop must show focus once its focus transition ends, never land on something hidden, and Tab must come back round. No trap was found on any page. One defect: the Plays Department and Readiness filters showed no keyboard focus (the select's outline is off; the wrapper only changed a 1 px border colour). They now show the page's 2 px green ring on `:focus-visible` | `e6eadb274` | 32 passed (desktop-chromium + mobile-chromium, pinned 149, on `next build` + `next start`); before the fix Plays failed on exactly those two selects. Visual baselines and axe: 50 passed, unchanged. Firefox/WebKit: 32 passed (desktop-firefox, pinned firefox-1532; desktop-webkit, pinned webkit-2311; `FJ_ENGINES=all`, same build), no new defect; recorded in this commit |
| Desktop offline (FRONT-006): an approval tried while offline was not sent and the app said "It's still waiting for you", but it stayed hidden from the queue and the tray count until restart (the hold was never released on that path). It now goes back in the queue. New rendered tests: offline (says Offline, nothing sent, back in the queue, sent exactly once when online) and reduced motion (no endless animation on any view) | `037207cd2` | Rendered desktop: 20 passed (mac-webkit and windows-chromium, light and dark, 960×640); before the fix the offline test failed in all four, at the queue after reconnecting. Unit test extended (failed first, then passes): vitest 123, node 11, tsc and vite build OK. Not the packaged app or a device |
| Browser extension (`apps/extension`; **no FRONT row in this plan — Algo to decide where it belongs**; Front does not add one). Security defect (`42d4365e7`): `externally_connectable` and host permissions included `https://*.vercel.app/*` and `http://localhost:3000/*`, and the sign-in hand-off stored whatever `apiBase`/`appBase` the sender gave. Any site on that shared host could sign the extension into its own session and point every later request (Ask, page context from LinkedIn/Gmail/Outlook/Salesforce/Slack) at its own server. Now only `https://gravitre.app` may hand over a session, only for Gravitre's API and app; a stored session for another address counts as signed out; the two origins are gone from the manifest; the store zip no longer carries tests | `42d4365e7` | New `apps/extension/tests/background-auth.test.mjs` runs the real `background.js` against a stand-in for `chrome.*`: 5 passed; 4 failed before the fix. Store packager: 23 files, manifest has no `vercel.app`/`localhost`, `providers.js` unchanged. Brand check PASS (`42d4365e7`). **The public `extension-latest` zip is built from `main` and still has the defect: it needs a release from `main` by the release owner (Front does not touch `main`), and a version bump so installed copies update.** Not loaded in Chrome here |
| Browser extension, messages from page scripts: every background action (approve, run an action or workflow, chat, read conversations, sign out, switch workspace, register a site) answered any sender, including the extension's own scripts on LinkedIn, Gmail, Outlook, Salesforce and Slack, which a page that took over its renderer can drive. Those scripts only send `OPEN_SIDE_PANEL` and `ENRICH` and don't relay page messages, so this is defence in depth. Now everything else answers only the popup and side panel. Also checked: page scripts skip inputs, text areas, selects, editable and hidden elements, as the README says | `968088856` | Extension node tests: 7 passed; the new page-script test failed before the fix. Not loaded in Chrome here; ships only with a release from `main` |
| Browser extension, popup and side panel rendered (new `apps/extension/e2e`, pinned Chromium 149, light and dark, signed in / signed out / offline, real `background.js` behind a `chrome.*` stand-in). Found and fixed: (1) light-theme primary buttons failed WCAG contrast (white on `#0b8a5c`, under 4.5:1): the extension now uses `#087a51`, the web and desktop brand green; the on-page overlay had the same value and is aligned; (2) the popup's Ask box and the side panel's composer showed keyboard focus only as a 1 px border colour change: now a visible ring, as on desktop. Offline, the popup has nothing focusable by design (Ask and approving paused). No request outside Gravitre in any state | `8f5bd4a64` | 12 passed; with the old stylesheet 6 failed (contrast in 5, focus in the popup). Store zip: 23 files, no `e2e/` or `tests/`. Node tests 7 passed; brand check PASS. Not the installed extension; Chrome only |
| FRONT-007 phone design (founder review, 2026-12-10): screenshots of the current build (12 screens, iOS WebKit and Android Chromium) and a branded design mock (`apps/mobile/design/phone-mock.html`: splash, sign-in, code, approvals, detail, reject sheet, assignments, assignment, activity, ask, conversation, talk, workspace and account sheets, plus Driving mode listening / answering / paused-and-saved; light and dark) were sent to the founder. **Implementation waits for the founder's approval.** Today the phone app has no splash or launch screen, no dark theme, and no brand styling; the native iOS and Android projects are not generated. The mock uses the web and desktop tokens, Geist and the two-bar mark; Driving mode shows no answer text and never asks the driver to approve or pick up the phone. It says nothing about CarPlay or Android Auto | `d3e599231` | Mock rendered in pinned WebKit (iPhone 13) and Chromium (Pixel 7), light and dark: 17 screens each. Not the app, not a device |
| FRONT-007.D3 phone, continue an Ask conversation in Talk: an open conversation offers "Continue by talking". Talk reads that conversation first (Talk stays on "Checking…" until it is read), sends the first turn with its id and last 20 messages, and creates no new conversation. If it can't be read, Talk says so and starts a new one rather than adding to it blind. The hand-off is pinned to the workspace and dropped for good on a switch. Behaviour only; no restyling | this commit | vitest 117 (4 new tests failed without the change), `tsc -b`, vite build; rendered `phone.spec.ts` 12 passed (iPhone WebKit, Android Chromium, small WebKit), with axe and fit checks on the continuing Talk screen. Not a device |

The phone uses the same backend endpoints, `x-org-id`/`x-environment` scoping and decision rules as desktop, by importing the desktop modules. It adds no business logic or access rules of its own. Details: `apps/mobile/APPROACH.md`.

FRONT-002 mobile rows:

| Capability | Phone | Status |
|---|---|---|
| Sign in from the web, secure session | `/mobile/connect` → `gravitre://` (S256 handoff, no token in the link) | Local PASS; integrated and device runs pending |
| Approvals: list, decide, hold an unknown outcome | Approvals tab | Local PASS |
| Assignments: list, approve, reject, pause | Assignments tab | Local PASS |
| Workspace switch | Header picker | Local PASS |
| Activity | Activity tab | Local PASS |
| Nexus (Ask) | Ask tab | Local PASS |
| Voice (Talk) | Ask tab → Talk | Local PASS; microphone on a device NOT RUN |

## Interface requests (routed through Algo; Front does not change Core)

1. Core: done. `client: "mobile"`, the S256 handoff and server-side sign-out are published (`e295cdf65`) and Front uses them. Open, non-blocking: a `"mobile"` conversation origin. It needs the API and the `conversations_surface_check` constraint; Core's private candidate `c45a285` covers both and is in integration review. Order: migration, API release, then the Front opt-in. The phone sends no surface until then. Details: `FRONT_007_SESSION_CONTRACT.md`.
2. Core: CR-3 `linkedRecords` and `attributionStatus`, needed for verified Goal results.
