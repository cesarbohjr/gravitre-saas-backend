# Front: human verification checklist (Web and Desktop launch batch)

This answers item 4 of the founder priority update on #638. Each row is a check that only a person or a credential
holder can run. Automated Front evidence (unit tests, fixture journeys, axe, disposable-profile runs) is reported
separately and does **not** count toward any row here.

**Build to review.**
- Web: the `development` commit named in the latest Front report on #638, deployed to a non-production origin by
  its owner. Never production.
- Desktop: the same commit, built with `apps/desktop` → `pnpm tauri build`. QA identity:
  `--config src-tauri/tauri.qa.conf.json`, plus the QA origins. See `FRONT_006_DESKTOP_RUNBOOK.md`.

**What to return.** Post it on #638 under the row number:
- the build commit;
- the OS/browser and version;
- PASS / FAIL / BLOCKED;
- the evidence listed.

No credentials, customer data or real account names in the issue. Use synthetic tenants.

## A. Brand and design approval (founder or design owner)

| # | Check | Where | Evidence to return |
|---|---|---|---|
| A1 | Settings › Clients (partner program): join, add client, held-create note, linked-elsewhere card | Web, desktop width and 375 px phone width, light and dark | 4 screenshots per theme; approve or list changes |
| A2 | Home, Goals, Plays, Approvals, Assignments, Run detail | Web, 1440 / 1280 / 768 / 375 | Screenshot set; approve or list changes |
| A3 | Desktop app: six views, approval detail, reject form, command bar | Installed Desktop, light and dark, at 960 × 640 | Screenshots; approve or list changes |
| A4 | Visual baselines still failing in the fixture suite (`home`, desktop and mobile) | `e2e/front-journey/__screenshots__` and the diff from the latest run | "Replace baseline" or "fix the page": a human decision. Front never replaces baselines on its own |

## B. Screenshot and screen-reader review (accessibility reviewer)

| # | Check | Tool | Evidence to return |
|---|---|---|---|
| B1 | Settings › Clients flow by keyboard only: tab order, visible focus, dialog focus trap and return, the held note announced as an alert | Chrome + NVDA (Windows), or Safari + VoiceOver (macOS) | Short recording or a step log; any announcement that is missing or wrong |
| B2 | Approvals: approve, reject with reason, and the unconfirmed-answer hold announced | Same | Step log |
| B3 | Desktop approval window and tray notifications read correctly | Installed Desktop + NVDA / VoiceOver | Step log |
| B4 | 200% zoom and 320 px reflow on Clients and Approvals | Browser zoom | Screenshots; no horizontal scroll and no lost controls |

### B1 in steps: Settings › Clients, Add a client (NVDA or VoiceOver)

Build: `303875c` or later on `development`, served on a non-production origin with a synthetic MSP owner whose
workspace is already a partner. Use one pairing per run: **Chrome + NVDA** on Windows, or **Safari + VoiceOver**
on macOS. Mouse and trackpad stay untouched. Record the OS, browser, screen reader and their versions, then
PASS / FAIL per step with what was heard. Automated keyboard checks (`e2e/front-journey/msp-clients-keyboard.spec.ts`)
do not count toward any step.

| Step | Do | Expect to hear / see |
|---|---|---|
| B1.1 | Open Settings › Clients. Tab to **Add client** (or **Add your first client**) and press Enter | Dialog announced with its name "Add a client" and its description ("A new workspace you own…"). Focus is inside the dialog, on "Create a client workspace" |
| B1.2 | Tab through the whole dialog twice | Mode choice, Client name, Plan, Your price to the client, Billed, Cancel, Close, then back to the start. Focus never leaves the dialog and is always visible. Create workspace is skipped until a name is typed |
| B1.3 | Press Escape. Then reopen and close with Cancel, then with Close | Each time, focus is announced back on the button that opened the dialog |
| B1.4 | Type a name, then type `abc` as the price | "Enter the price as a number, like 199 or 199.50" is announced **once**. The price field is reported invalid. Create workspace is unavailable |
| B1.5 | Replace the price with `199` | The error is gone, the field is no longer invalid, and its hint reads "In US dollars. Optional, you can set it later." |
| B1.6 | With the server set to refuse the create (a synthetic owner without permission), press Create workspace | While it is sending, focus stays on Create workspace (reported unavailable). Core's reason, ending "Nothing was created.", is announced. Focus is still on Create workspace, and the dialog and the typed name are still there |
| B1.7 | With the create left unanswered (stop the API after the request is sent), press Create workspace | The dialog closes, the held note "We couldn't confirm whether … was created." is announced as an alert, and focus is back on the opener |
| B1.8 | Press Create workspace twice quickly in B1.6 or B1.7 | Only one create request reaches the server (check the API log). There is no automatic retry |

## C. Role-specific authorized accounts and real-user sessions (Integration Lead, with Core)

Runs only once the disposable runner reaches Auth with independent readback. Until then the status is
**BLOCKED — runner** and Front reports it as unverified.

| # | Role | Journey | Evidence to return |
|---|---|---|---|
| C1 | MSP owner (synthetic) | Sign in → Settings › Clients → join → create a client → the client appears; the SQL/API readback shows exactly one workspace | Request IDs, readback output, screenshots |
| C2 | MSP admin | Same page: can add and edit; can't join (owner only) | Screenshots and the 403 text shown |
| C3 | MSP member | Sees "only owners and admins" and no controls | Screenshot |
| C4 | Create with a forced 503 (Core-side fault injection) | Create is held; no second POST; reconciled by hand | Network log showing one POST; the readback |
| C5 | Desktop → "Clients (partners)" link with another workspace selected in the browser | Locked card; zero `/api/msp/*` requests until the explicit switch | Network log |

## D. Signing, notarization and updater (release owner; credentials never on #638)

| # | Check | Evidence to return |
|---|---|---|
| D1 | Windows: Authenticode-signed NSIS installer, timestamped; tamper test fails | `Get-AuthenticodeSignature` output, SHA-256 |
| D2 | macOS: Developer ID-signed, hardened runtime, notarized and stapled; microphone entitlement present | `codesign --verify`, `spctl -a -vvv`, `stapler validate` output, SHA-256 |
| D3 | Updater: version N+1 installed over N keeps the sign-in and settings; rollback to N works | Runbook matrix rows 7–8 |
| D4 | Decide whether to drop the MSI bundle, which can't remove the saved sign-in on uninstall | Decision on #638 |

## E. Installed-app evidence (release owner or QA, per OS)

Fill in matrix rows 3–12 of `FRONT_006_DESKTOP_RUNBOOK.md` on Windows 10, Windows 11, macOS Apple silicon and macOS
Intel. Row 9 covers the new uninstall behaviour:
- Windows: the saved sign-in is gone after uninstall, whichever app-data choice was made.
- Windows: the uninstall confirm page shows the checkbox "Also delete Gravitre settings and cached data" (unticked by default) on one line, not cut off, at 100% and 150% display scaling.
- Windows: app-data folders are kept or deleted as chosen.
- Windows: an update keeps the sign-in.
- macOS: `--remove-saved-credentials` removes the Keychain item.

**Status today.** Every row in A–E is NOT RUN. Front will mark a row passed only when a reviewer returns the evidence
above for the named build.
