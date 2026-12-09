# Front handoff: Ask, Quick Ask and Approvals, from 945479cf2

Release status: **open**. This package claims none of M1, M2 or M3. `fee2a2b` stays pinned.

## Identity

| | Commit | Tree |
|---|---|---|
| Base (verified, already integrated by Algo in `de11a28`) | 945479cf22d142511db412d90f43d8da2b477667 | 0b495eb01904c894350af3851b3ae399e41e3a5e |
| Head | 97c0ef8111b8e5ed9eaecdd865d50303901c257a | a0f5e79c4b52f723fd486f3512e57f8ad8593249 |

- **Two new commits, five files**, all under `apps/desktop`, `apps/web` or `e2e/front-journey`. No Core file changed.
- `files.sha256` lists each file's pre-image and post-image hash.
- **Applying them:** Algo reports that `da6ab5e` changes no Front file. If so, both patches apply onto `da6ab5e` exactly as onto `945479cf2`.
- **Not done here:** I didn't check them against `de11a28` or `da6ab5e`, because neither commit is in this session.

Run `./verify.sh /path/to/clone-with-945479cf2`. It checks:
- checksums, the base tree and the bundle;
- the head, its tree, and the order of the two commits;
- that only Front paths change;
- the pre-images, the tree after `git am`, and the post-images.

It changes no branch.

## Ordered commits

1. `a7219e3d6`: Desktop: Ask and Quick Ask keep unsent messages in their workspace.
2. `97c0ef811`: Approvals: no second Approve after an unconfirmed decision.

## 1. Desktop Ask and Quick Ask (same boundary as Voice)

### What was wrong
Both views send in two steps: start a conversation, then ask in it. If the first step came back after a **workspace or environment switch**, the message was asked with the new workspace's session.

### Fix
Both views use the store's existing `scopeCheck`. A message whose conversation was still being started stays **unsent**.

### Behaviour that was already right (now under regression)
- **Sign-out** already stopped both steps.
- **A sent question** is asked once. It isn't cancelled or retried, and its answer doesn't show in the next workspace.
- **A failed answer** is announced and not retried.

### Accessibility
- In Quick Ask, the waiting line is now a polite `role="status"` region, and errors are a `role="alert"`.
- The typing dots are `aria-hidden`.
- Focus starts in the Quick Ask composer.
- Layout and copy are unchanged.

### Regression
`src/__tests__/ask-stops-with-its-workspace.test.tsx` (11 tests) uses the real `StoreProvider`, `Ask` and `QuickAsk`, with `fetch` mocked per `x-org-id`.

| Case | Ask before → after | Quick Ask before → after |
|---|---|---|
| Control: asked once in one workspace | pass → pass | pass → pass |
| Unsent, then switch: not asked in B | **fail** (asked as `org_b`) → pass | **fail** → pass |
| Unsent, then sign-out: nothing asked | pass → pass | pass → pass |
| Sent, then switch: asked once, no retry, answer not shown in B | pass → pass | pass → pass |
| Failed answer: announced (`role=alert`), not retried | pass → pass | **fail** (not announced) → pass |
| Status region is polite; focus starts in the composer | (none) | **fail** → pass |

### Not changed
- Scoped agent choice.
- Keychain session storage.
- Offline decision reconciliation.
- The Voice fix.

## 2. Web Approvals: an unconfirmed decision (M1 rule)

### What was wrong
When Core gave no answer to an Approve or Reject (a timeout, lost connection or 5xx), the page showed a generic error and **offered Approve again on the same request**. This happened on desktop and phone, by button, mobile dock and the A shortcut. A decision like that may or may not have gone through.

### Fix
The page now uses the existing `classifyWriteFailure` rules from `lib/write-outcome.ts`. When the outcome is uncertain:
- the request is held: Approve, Edit-then-approve, Reject, the A and R shortcuts and the phone action dock are withheld until the person reloads;
- an existing-style `role="status"` notice says "Gravitre didn't get an answer about your decision, so it may or may not have gone through. Reload to see what was recorded before deciding again.";
- focus moves to that notice, because the pressed control is now disabled or gone.

Also:
- Nothing is retried.
- The request stays listed as "Waiting on you": no ran, failed or revoked state is invented.
- A refusal Core did answer (403) stays a refusal.
- The lock line keeps its normal text instead of claiming the person lacks admin access.

### Rendered check
`e2e/front-journey/approval-unconfirmed.spec.ts` covers a 504 case and a 403 control, each run on the desktop and phone projects.

| | Before the fix | After |
|---|---|---|
| Unconfirmed: Approve not offered again | **fail** on desktop and phone ("Approve offered again after an unconfirmed submission") | pass |
| 403 control | pass | pass |

Before-fix log: `evidence/negative-controls/approvals-unconfirmed-before-fix.txt`. Screenshots: `evidence/rendered/*-approval-unconfirmed.png`.

## M1 readout

**Joined: PENDING.** No execution-produced Core responses were supplied this round.

**Mocked:** the M1 consumer harness ran in the targeted web run.
- The 10 mock cases pass, including 5 deliberately broken variants caught.
- The joined case is skipped.

The harness checks five stages for one run, plus the same rules on the Goal ledger:
- before approval;
- verified write with the SLA total unchanged;
- later independent credit, exactly once, on the original Goal;
- measurement withheld (partial or unknown, never zero);
- accepted but unverified.

The web Approvals case above adds the rendered "indeterminate approval, no second Approve" behaviour.

When Algo supplies the fixture, run this from `apps/web` on `97c0ef811`:

`M1_JOINED_FIXTURE=<path> npx vitest run __tests__/gravitre/m1-consumer-view.test.ts`

**Still to do on the joined run:** the same Goal, run and receipt shown in the rendered Goal, Approvals, assistant and Voice surfaces, plus:
- scope switch;
- late response;
- timeout and reconnect;
- cancelled speech.

The Front shows no per-run measurement, deciding user, revoked or expired state, or completion that Core doesn't publish.

## Evidence, split by provenance

### Local mocked (unit, jsdom), run on 97c0ef811

| Check | Result |
|---|---|
| Desktop `tsc -b` | exit 0 |
| Desktop Vitest | 11 files, **72 of 72** |
| Desktop node tests | 5 of 5 |
| Desktop `vite build` (front-end bundle only, not Tauri) | exit 0; 21 files hashed in `evidence/build/desktop-dist.sha256` |
| Web `tsc --noEmit` | exit 0 |
| Web ESLint on the changed page | 0 errors |
| Web targeted Vitest (approvals, IA, reconciliation, contextual ask, M1) | 35 passed, 1 skipped (the joined M1 case) |
| Negative controls | Ask/Quick Ask spec on the old code: 4 fail, 7 pass. Approvals spec on the old code: 2 fail, 2 pass. |

### Local rendered (isolated fixtures, production build, pinned browser)

- **Runner:** `@playwright/test` 1.61.1, launching Chrome for Testing **149.0.7827.55** (revision 1228), recorded in `evidence/rendered/runner.txt`.
- **Server:** `next build` of `97c0ef811` (exit 0, 157 s), then `next start`. Nothing leaves localhost; Vercel edge scripts are stubbed and recorded.
- **Full front-journey suite: 67 passed, 0 failed, 43 skipped by design.**
  - The 67 are the earlier 63 plus the 4 new Approvals cases.
  - Of the skips, 40 are responsive cases that run only in the desktop project (the phone size is one of their five widths) and 3 are cases for one viewport only.
- **Coverage:**
  - Goal ledger states (unmeasured, measured zero, incomplete);
  - admin, member and MSP authority, with 403 handling that moves focus to the section heading;
  - mobile toast clearance;
  - same-tab, cross-tab and environment switches;
  - 8 pages at 5 widths;
  - the unconfirmed Approve on desktop and phone.

### Authenticated hosted: NOT RUN
This needs separate authorization; the plan is below.

### Installed device: NOT RUN
This needs Windows and macOS machines; the matrix is below.

### Signed distribution: NOT RUN
This needs a signing decision and keys. Nothing was signed or distributed.

## M1 stages as the Front shows them (mock fixture)

| Stage | Goals (originating Goal) | Approval UI | Assistant and Voice badge | Completion notice |
|---|---|---|---|---|
| Before approval | "Waiting on your approval"; total unchanged | Approve offered | Needs approval | none |
| After write verification, before SLA measurement | "Verified success"; total unchanged | no Approve | Complete (the write is confirmed) | yes, for the write |
| After independent SLA credit | total moves once, only here | none | unchanged | none |
| Measurement withheld | total marked Incomplete, never a new value or zero | none | unchanged | none |
| Accepted but unverified | not verified | no second Approve | Outcome unconfirmed | none |
| Uncertain submission (timeout or 5xx) | unchanged | Approve, Reject and shortcuts withheld until reload; status notice focused; no retry (web Approvals rendered on desktop and phone; assistant) | unchanged | none |

The Front shows no per-run measurement, no deciding user and no revoked state: Core publishes none of them.

## Authenticated acceptance plan (role-separated, isolated): prepared, not run

Every point below needs **separate authorization**. Nothing here was run.

1. **Target.** A non-production deployment of the exact head, with its own Supabase project, a staging or ephemeral Core, and synthetic workspaces only. Not gravitre.app, not production secrets.
2. **Accounts.** One per role, each in its own browser context:
   - SMB owner;
   - SMB member;
   - MSP operator who is admin in the MSP org and a member in a client org;
   - enterprise admin;
   - enterprise member;
   - platform admin with no selected org.
3. **Workspaces.** Two orgs, each with production and staging environments, so switches cross both org and environment.
4. **Per role:**
   - Goals, Goal detail ledger, Approvals, Plays, Run detail, the assistant (text and Voice) and enterprise settings;
   - admin controls present only for owner or admin in the exact selected org, and absent for everyone else, including the platform admin with no org;
   - a 403 removes controls and leaves read access;
   - no console errors.
5. **Isolation:** same-tab, cross-tab and environment switches with a slow Core answer; sign-out and sign-in as another role in the same browser profile.
6. **Desktop.** The same roles, signed in to an unsigned local build, covering:
   - agent choice per workspace;
   - assignment decisions while offline and with no answer;
   - sign-out leaving no agent choice, unconfirmed decision or tray count.
7. **Evidence.** Screenshots or video per role and route, console logs, and request scopes (`x-org-id`, `x-environment`), stored with the run. Labelled authenticated, not mock.

## Desktop install, update and uninstall matrix: prepared, not run

These facts come from source:
- Version 0.4.1 and identifier `app.gravitre.desktop`.
- `createUpdaterArtifacts: false`, and no updater plugin.
- Windows `certificateThumbprint: null`; no Apple signing identity or notarization.
- Credentials are stored in the OS keychain (`keyring`).

| Scenario | Windows | macOS | Proof to collect | Blocked by |
|---|---|---|---|---|
| Install | Unsigned NSIS or MSI; SmartScreen warns | Unsigned; Gatekeeper blocks without an override | Installer log, first launch, `gravitre://` registered | Code-signing certificate; Developer ID plus notarization |
| Credential storage | Credential Manager | Keychain | `secret_get` after a restart; no token in web storage | none (local) |
| Update | Manual reinstall; the app only says a newer version exists | Same | Version after reinstall; session kept | Updater decision and keypair, `createUpdaterArtifacts: true`, published `latest.json` |
| Invalid signature | Not testable: no updater means no signature check | Same | With an updater: a tampered artifact is refused and the current build is kept | Updater public key in config; signed artifacts |
| Rollback | Uninstall, then install the older build; no downgrade guard | Replace the app | Older build runs; session valid or cleanly re-asked | A downgrade-policy decision |
| Uninstall | App removed; Credential Manager entries and WebView2 data remain | App removed; Keychain items and WebKit data remain | List of what remains | A product decision on clearing credentials at uninstall |
| Sign-out and switch cleanup | Implemented: session, unconfirmed decisions, agent choices, tray counts; Voice turns stop (945479cf2); unsent Ask and Quick Ask messages stay unsent (a7219e3d6) | Same | Desktop store tests (mock) | none |

### Exact-build checks to run on the integrated head (prepared, not run)

1. **Web, FRONT-004/005.** Build exactly the integrated commit on a non-production deployment. Record the commit, the build ID and the hosted URL, then run the front-journey suite against that URL with the pinned runner. The command is the same as here, with `PLAYWRIGHT_BASE_URL` set to the hosted URL.

   With per-role sessions, run the authenticated plan above, including:
   - keyboard-only Approve through to an unconfirmed result;
   - the status and focus checks on desktop and phone sizes;
   - a screen-reader spot check of Approvals, Goals and Quick Ask.

2. **Desktop, FRONT-006.**
   - **Build:** run `tauri build` on Windows and macOS from the same commit, and record the installer hashes. The front-end bundle must match `evidence/build/desktop-dist.sha256` when built from this head.
   - **Matrix:** install, keychain, update (reinstall), rollback (older build) and uninstall.
   - **Invalid signature:** testable only once an updater key and signed artifacts exist.
   - **Labels:** installed-device evidence is kept separate from signed-distribution evidence.

## Remaining dependencies (Core or approval only)

| Gate | State | Dependency |
|---|---|---|
| M1 joined readout | PENDING | **Algo:** Codex's execution-produced Core responses for one run: Goal ledger, approval response, `task_state.lifecycle_envelope`, durable receipt, and the later independent SLA result credited to the originating Goal. **Codex:** the Goal confirmation fixture with the sealed `due_by`, and the non-UTC fix. |
| M2/M3 authenticated hosted | NOT RUN | **Approval:** a non-production deployment, per-role test accounts, isolated data |
| Installed desktop | NOT RUN | **Approval:** Windows and macOS machines to install the exact build |
| Signed distribution | NOT RUN | **Approval and keys:** code-signing identities, notarization, an updater keypair |
| FRONT-007 native mobile | Postlaunch | Unchanged. Responsive web is not a substitute. |

## Constraints kept

- Nothing was pushed, deployed, signed or distributed.
- No managed migration, production-secret workflow, live provider, real sign-in or customer data.
- No Core-owned file was changed.
- No automatic retry, and no new authority to approve or run actions in parallel.
