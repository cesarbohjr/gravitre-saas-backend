# Front handoff to Core, Voice, Algo and Nexus — 2026-12-10

From: Front engineering (web `apps/web`, desktop `apps/desktop`, browser extension `apps/extension`, phone `apps/mobile`, packaging).

**Where everything is:** branch `development`, head `9cfd80bc0` at the time of writing. `main` is unchanged at `3e489a3d7`. Nothing has been deployed, signed, released or migrated by Front.

**How to read this:**
- Statuses are Complete, In Progress, Blocked or Not Started. Code on `development` is not the same as Complete.
- Nothing here is M1, M2, M3 or release certification. The 12 QA gates and E01–E24 traceability are unchanged.
- The authoritative checklist is the Master Plan Command Centre. Front's mirror is `docs/delivery/FRONT_MASTER_PLAN_STATUS.md`, and Algo reconciles the two.
- Each request below is addressed to one team, says what Front needs, and says what Front does once it's done. Front does not change Core-owned code, authentication, the QA gates or `main`.

---

## 1. Is all Front work on `development`?

Yes. Checked on 2026-12-10:
- Every Front file on this session's working branch `claude/pensive-edison-wq49yx` is either the same on `development` or an older version that `development` has since replaced. The check compared each differing file's blob with the file's history on `development`.
- The earlier Front work arrived as Front Batch 1 (`6ccc9da65`), Batch 2 (`46e71319f`) and Batch 3 (`9eba45a5e`). Everything after that went to `development` directly.
- PR 640 (animated splash, branch `claude/project-thread-tfty47`) is merged into `development`.
- `development` has 94 Front commits that are not on `main`.

**One item that is not on `development` and is not Front's:** `33b78a0aa` "fix(security): pin cross-spawn 7.1.0 across root and web dependency locks" (CesarJr, 2026-12-01).
- It exists only on Core and Voice experiment branches and on this session's branch.
- It touches the root `package.json` and lockfiles as well as `apps/web`. `development` still resolves `cross-spawn@7.0.6`.
- Front has not ported it, because it is another owner's change to shared dependency files. → **Algo**: decide whether it lands on `development`, and who lands it.

---

## 2. What Front has done to date (summary)

### Web (`apps/web`) — FRONT-001 to FRONT-005

**Decisions that may not have reached Core:**
- Approvals never send a second Approve or Reject after an answer that wasn't confirmed. This covers the Approvals page, Trust & Safety, Run page execute/graph/batch approvals, the Home quick Approve and Assignment decisions.
- An unconfirmed decision is held and announced, with focus kept. Core's HTTP status is kept, so a refusal is never confused with no answer.

**Assignment Push:**
- Reads are pinned to the workspace.
- No POST is sent unless the hold was saved first.
- The hold survives a reload until Core settles it.
- A `409 outcome_uncertain` is never called "Nothing was pushed".
- A later delivery time from Core does not release the hold.

**Goals:**
- Each run shows its trace from proposal to measurement.
- The same receipt on a replay counts once.
- An uncertain cancel isn't shown as plain cancelled.

**Workspace isolation:**
- Data is dropped and reloaded on any change of organization or environment.
- Admin controls fail closed unless the selected workspace and the authenticated workspace match exactly.
- Enterprise federation and MSP access stay within one workspace.
- DEC-017 uses one backend resolver. DEC-016: a Voice stream that closes before its first byte is shown as unavailable.

**Next.js:** upgraded to 16.4.5 (`9ff219665`).

**Accessibility and engines:**
- axe WCAG 2.2 checks.
- Keyboard tab-order and visible-focus checks on 16 pages.
- The top bar reflows at doubled text size.
- The journey suite passes in Firefox and WebKit.
- The visual comparisons refuse to run on a browser build other than the one the reviewed baselines were made on (`2ea299fff`).

**Evidence (exact candidate `9ff219665`):**
- `next build`: 430/430 pages.
- Journey suite, pinned Chromium: 181 passed, 0 failed.
- Firefox and WebKit functional journeys: 62/62 each.

### Desktop (`apps/desktop`) — FRONT-006

- Deep links, notifications, offline queue and recovery of approvals.
- The QA build is a separate app with its own build profile, and refuses to start if the profile is missing or doesn't match.
- Sign-in uses Core's S256 handoff (`604c1c22d`), and sign-out revokes the device session on Core (`24858d22b`).
- Voice stops with the workspace it started in.
- App zoom with Ctrl/Cmd + and −, from 80% to 200%, with reflow (`26268e374`).
- Keyboard and dark-theme rendered checks.

### Extension (`apps/extension`)

- Only gravitre.app can sign the extension in (`42d4365e7`).
- Only the popup and the side panel can make it act (`968088856`).
- Readable buttons and visible focus (`8f5bd4a64`).
- The side panel reflows at 320 CSS px (`8f03e7e5f`).

### Phone (`apps/mobile`, Tauri 2) — FRONT-007

**Built:**
- Sign-in through Core's S256 handoff, with no token in the callback (`8223da7a0`). The session is kept in the Keychain on iOS. Signing out revokes the session on Core.
- An isolated QA profile.
- Approvals: list, detail, reject sheet, and an unknown outcome is held.
- Assignments, Activity (Core's 503 is shown as unavailable), workspace switching, Ask (Nexus) and Talk (Voice, tap to talk).
- "Continue by talking" on an Ask conversation (`82d3444c0`).

**Native iOS and Android design (slices 1–6):**
- The shell, approval detail, assignments, Ask and Talk.
- Splash, sign-in, workspace and account sheets.
- Driving mode screens: layout only, and not reachable in the app.

**From the founder's Dec 10 designs:**
- An animated "Gravity" launch splash with tap to skip (PR 640, plus `6160c4d96`).
- New Account sheet counts, and the Today, Agents, Agent and Settings screens (`610f479f1`).
- Car copy: approvals stay on the phone (`f26a00e5f`).

**New today (`9cfd80bc0`):**
- **Face ID / screen lock before Approve.** It asks when the risk is medium, high or not known. Reject and Pause never ask. A cancelled, failed or missing unlock sends nothing.
- **Light/dark picker:** System, Light or Dark.

**Driving and car, all behind the gate:**
- The Driving state mapping from Voice's contract (`f11cd3b1a`).
- The CarPlay and Android Auto screens as data (`791abdb16`).
- The Driving session client for Voice's socket contract (`939da3c94`). It is tested only against a fake socket.

**Evidence at `9cfd80bc0`:**
- vitest: 242 passed.
- `tsc -b` clean; vite build OK.
- Playwright: 40 passed (iPhone WebKit, Android Chromium, small WebKit, and both dark projects).
- Brand check PASS; `cargo check` and `cargo test` OK.

**Not run anywhere yet:** on a real iPhone or Android phone, a simulator or a car.

**Driving and automotive status** (`docs/delivery/FRONT_007_DRIVING_AND_AUTOMOTIVE.md`):

| Item | Status |
|---|---|
| D2, D3, D10 | In Progress |
| D1, D4, D5, D9 | Not Started |
| D6, D7, D8 | Blocked |
| C1 (CarPlay) | Not Started (phase 3) |
| A1 (Android Auto) | Blocked: no eligible category. Gravitre will not be listed as another kind of app. |

Driving mode stays unreachable until the activation conditions in §3 and §4 are met.

---

## 3. Core — what Front needs

1. **The `"mobile"` conversation origin (FRONT-007.D2).**
   - The API change (`5a254420d`) is on `development`. The constraint is the `conversations_surface_check` migration.
   - Please confirm when the migration and the API release are live, in that order. The migration needs explicit human approval for production.
   - Front then turns on the phone's opt-in: one change in `apps/mobile`. The phone sends no surface until you confirm.
2. **Persistence of spoken turns (D2).**
   - Confirm that every Driving turn, both the user's and the assistant's, is saved to the authenticated conversation history, with no raw audio kept.
   - Give the field or test that proves it.
3. **Waiting-only approvals for Driving (activation blocker, with Voice).**
   - The general Talk socket advertises `write_confirm_policy:"nl_yes_same_path_as_text"`, so a spoken "yes" can approve.
   - Driving needs a policy the server enforces: no approval, dispatch or retry can come from voice, and it is verified on Core's side. Filtering on the client can't enforce this.
   - Please say how a session declares Driving and how Front can observe that the policy is in force, for example a `write_confirm_policy` value in `session.ready`.
4. **Choosing the latest conversation (D3).**
   - Core needs a way to select the user's latest conversation, scoped to the actor and the workspace.
   - It must give an observable success carrying the chosen `conversation_id`, and explicit outcomes for empty history, lost access and an ambiguous choice.
5. **WebSocket token transport (with Voice).**
   - The contract puts the bearer token in an Authorization header, which a web view's WebSocket can't set. The query `access_token` would put the token in proxy and server logs, so Front won't use it on the phone.
   - Options: a native socket that can send the header, a short-lived single-use ticket from an authenticated POST, or another option you prefer. Please decide, publish it, and Front will adopt it.
6. **CR-3 `linkedRecords` and `attributionStatus`.** These are still needed for verified Goal results on the web.
7. **Retention and deletion controls for Driving conversations (D7, §5 of the directive).** Please say what exists, or when it will.
8. **Agent tool permissions on the phone.**
   - The Agent screen reads `GET /api/agents/{id}/tool-permissions`. It is admin-only today, and non-admins see no "Can use" section.
   - Please confirm that this is intended, or say whether there is a read for members.
9. **Phone Face ID: no action needed.** For awareness: the check happens only on the phone. Core is not told an unlock happened, and nothing changed in sign-in or session security. If Core ever wants a proof that the device was unlocked, that is a new contract and Front won't invent one.

## 4. Voice — what Front needs

1. **Hands-free contract (D1).**
   - Front has implemented the "Open, converse, close" section of `ff730e314` behind the gate (`939da3c94`). Waiting for `session.ready`, the PCM16 16 kHz frames, `speech.interrupted` and reply-id flushing, and generation-scoped reconnect are all done.
   - Please confirm the frame shapes against your current engine baseline, or name any change after `8a063d229`.
2. **Driving policy (with Core).** This is the same waiting-only approval enforcement as Core item 3. The activation gate stays shut until it is verified.
3. **Driving wording.**
   - No generated or fixed line may ask the driver to look at, unlock, read or tap the phone. That includes errors such as "I couldn't finish that just now. Try it again in a moment.", which is fine, and any approval narration ("An approval is waiting. Saved for when you're parked.").
   - Please confirm that this is guaranteed on the server for Driving sessions.
4. **Session recovery after network loss (D5).**
   - Say what the server guarantees when a turn may have arrived: Front will never resend a turn that may have arrived.
   - Say how to resume the same conversation: Front resumes only an ID that the server named.
5. **Token transport.** This is the same question as Core item 5.
6. **Tool names while thinking (CarPlay C2).**
   - The design's "Checking HubSpot and Gmail" needs tool names that the contract doesn't send, so Front shows "Working on it".
   - If you want the named line, add an optional field and Front will use it.
7. **Intent to resume a conversation (D3, with Core).** Voice needs to recognise "continue my last conversation" and carry Core's chosen ID back.

## 5. Nexus — what Front needs

1. **A spoken recap of a resumed conversation (D3).**
   - When Driving resumes a conversation, give a short spoken recap of the authorised context.
   - Front shows nothing and adds nothing: the recap is yours.
2. **Driving-safe answers.** Answers during Driving must not ask for screen interaction and must not turn a "yes" into an approval. This is the same rule as Voice item 3, applied to the assistant's text before it is spoken.
3. **Ask on the phone.**
   - The phone's Ask uses `/api/assistant/chat` and sends no surface until Core's `"mobile"` origin is released.
   - Please confirm that nothing in Nexus depends on a surface value for phone conversations.
4. **Agent context (optional).** The Agent screen lists assignments and "Can use" connectors. If Nexus can give a short one-line summary of an agent's recent work, Front can show it, but only if you publish a field for it.

## 6. Algo — what Front needs

1. **Reconcile Front's mirror with the Command Centre.**
   - Front's mirror is `docs/delivery/FRONT_MASTER_PLAN_STATUS.md`.
   - The new rows are: phone Dec 10 design pass (In Progress), and Face ID / screen lock plus the light/dark picker (In Progress: not run on a device).
2. **Integrated regression on the reconciled commit (FRONT-004, FRONT-007).**
   - Run the phone, desktop and web suites at `development` `9cfd80bc0` or later.
   - Run the joined captures on the integrated tree.
3. **The cross-spawn pin** (`33b78a0aa`, §1): decide whether it lands, and who lands it.
4. **Route the decisions that are not Front's:**
   - **D6, the locked phone: founder and security decision.**
     - Driving would need an audio background mode, plus Keychain `AfterFirstUnlockThisDeviceOnly` for the session.
     - Both loosen current controls, so Front won't change either without approval.
   - **Release owner:**
     - Android SDK access for the Android project and `RECORD_AUDIO`, and Android Keystore storage. `dl.google.com` is blocked here.
     - Real iPhone and Android phones and a car or head unit (D4, D5, D8).
     - The CarPlay entitlement request to Apple (C1).
     - Signing, notarization and the updater key for desktop (FRONT-006).
     - Hosted sign-in for each role (FRONT-003).
   - **QA:** reviewed Firefox and WebKit screenshot baselines (FRONT-005). Front does not create or replace baselines.
   - **Product and design:** design review against the approved baseline (FRONT-001). The founder also needs to review the phone's Dec 10 screens and the Face ID switch on device builds.
5. **Independent review (Agent 4).** Please route the phone approval unlock for an independent check: Approve gated, Reject and Pause never gated, nothing sent on a refused unlock, and the switch can only be turned off after an unlock.

---

## 7. What Front does next, without waiting on anyone

- Keep `development` green for every Front surface, and keep the status mirror current.
- Build the native audio-session plugin (D4/D5) to the point that is testable without a device. Device runs stay with the release owner.
- Turn on the `"mobile"` origin within a day of Core's confirmation.
- Adopt the token transport once Voice and Core publish it.
- Driving mode, CarPlay and Android Auto stay unreachable until §3.3, §4.2, D6 and the release owner's steps are done. Installing the app does not make Gravitre appear on a car's dashboard.

Front's contact for questions about this handoff is the Front engineering thread. Please reply with commit SHAs and test results.
