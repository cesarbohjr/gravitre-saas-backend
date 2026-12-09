# Front handoff: Voice stops with its workspace (on 252616b, for 4e0ab85)

Release status: **open**. This package claims none of M1, M2 or M3.

## 4e0ab85: not verified

Neither the shared package for `4e0ab85` nor the commit was available in this session. It wasn't uploaded, and it isn't in any repository or bundle here. I have not verified it.

The new work is therefore based on my last delivered head, `4020009cf`, which sits on private review `252616b`. To place it on `4e0ab85`:
- **If `4e0ab85` already contains my four P4 commits:** apply `new-patch-onto-4020009cf/0001-*.patch` (one commit, 3 files, all desktop).
- **If it doesn't:** fetch the bundle, or apply all five patches in `patches/`, onto `252616b`.

Either way, run the five-test Voice spec below, then the full desktop suite.

## Identity

| | Commit | Tree |
|---|---|---|
| Base | 252616b1a5363e564aa4498768f04fedbf00a1b7 | ca76414a67fe5a0de942c73f8e27878e90e86c2b |
| Previous head (delivered) | 4020009cfef763e8dbff62c2d7d0ad22f48232db | 3372b1a206eb194c0337a3f284322ef2542366e6 |
| Head | 945479cf22d142511db412d90f43d8da2b477667 | 0b495eb01904c894350af3851b3ae399e41e3a5e |

Run `./verify.sh /path/to/clone-with-252616b`. It checks:
- checksums, the base tree and the bundle;
- the head, its tree, the five commits and their order;
- that only Front paths change;
- the pre-images, the tree after `git am`, and the post-images.

It changes no branch.

## Ordered commits

1. `8b682c30f`: desktop agent choice per workspace; late account, agent-list and role answers dropped (delivered earlier).
2. `621552e7c`: M1 consumer view and its rules (delivered earlier).
3. `4e9243f82`: exact responsive cases (delivered earlier).
4. `4020009cf`: rendered checks against a production server (delivered earlier).
5. **`945479cf2`: new. Voice stops with the workspace it started in.**

## Item 2: what changed and why

**Agent selection per workspace:** already fixed and tested in commit 1, so I took the next independently testable FRONT-006 item.

**Bug.** A desktop Voice turn makes four requests in order: hear, start a conversation, ask, speak. Each request goes out with whatever session is current when it is sent. On `4020009cf`, these all happened (reproduced in the before-fix test run):
- A recording still in progress when you switched workspace was sent to **workspace B's** speech-to-text.
- Words heard in workspace A **started a conversation in workspace B**, then went to B's assistant.
- After you pressed End, the late answer was still added to the transcript.
- After you signed out, the late answer was still **played aloud**.

**Fix:**
- Each turn checks, before every next step, that it is still the current turn and still in the workspace and environment where it started. This uses the store's existing `scopeCheck`, which the store now exposes.
- Closing Voice drops a recording in progress unsent; this includes the close caused by a workspace switch or sign-out.
- A request already sent is neither cancelled nor retried.
- Nothing claims an outcome: if Core created an approval, it shows in Approvals from Core's own list.

**Regression.** The test renders the real `StoreProvider` with the real `Voice` and `VoiceStage`. `fetch` is mocked per `x-org-id`, along with `MediaRecorder` and `Audio`.

| Case | Before the fix | After |
|---|---|---|
| Control: one turn in one workspace hears, asks, answers and speaks | pass | pass |
| Recording in progress, then a workspace switch: nothing sent | **fail** (stt sent as `org_b`) | pass |
| Hearing pending, then a switch: no conversation, no ask, no sound | **fail** (conversation created in `org_b`) | pass |
| End while the answer is on its way: no transcript line, no sound | **fail** (agent line added) | pass |
| Sign-out while the answer is voiced: nothing plays | **fail** (audio played) | pass |

Logs: `evidence/negative-controls/voice-before-fix.txt` (4 fail, 1 pass) and `evidence/tests/`.

**Not changed:**
- Offline decision reconciliation (`recovery.ts`).
- Credentials (the OS keychain in `session.ts`).
- Ask and Quick Ask. A switch closes both within the same commit, so I added no guard I can't test. This is noted as a residual risk.

## Evidence, split by kind

### Mocked (run in this round on 945479cf2)

| Check | Result |
|---|---|
| Desktop `tsc -b` | exit 0 |
| Desktop Vitest | 10 files, **61 of 61** (56 before + 5 new) |
| Desktop node tests | 5 of 5 |
| Negative control: the new spec against the old `useVoice.ts` and `store.tsx` | 4 fail, 1 pass (as expected) |

**Not rerun, because no web or e2e file changed since `4020009cf`:**
- web typecheck and targeted tests;
- the M1 mock (10 pass, joined case skipped);
- the rendered journey on the pinned Chrome for Testing 149.0.7827.55 against a production server (63 pass, 0 fail, 43 by-design skips).

Those results and the pinned-runner qualification are in the previous package (`front-p4-252616b`, sha256 `623dbe9d…e507`).

### Joined: NOT RUN

Algo's execution-produced evidence was not supplied. The joined run, Goal ledger, approval response and lifecycle envelope have not been consumed.

When they arrive, run this from `apps/web`:

`M1_JOINED_FIXTURE=<path> npx vitest run __tests__/gravitre/m1-consumer-view.test.ts`

The fixture format is `M1Fixture` in `lib/m1-consumer-view.ts`.

**Joined acceptance would also need, on that same run in the rendered UI:**
- a wrong workspace or environment;
- a stale response;
- timeout and reconnect;
- cancelled speech;
- an indeterminate approval with no second Approve.

**Cancelled speech** on desktop now has the local regression above, but it is still mock evidence.

I relabelled none of the joined web build, focused checks or unauthenticated smoke that ran upstream.

### Authenticated: NOT RUN

The plan below needs separate authorization.

### Installed: NOT RUN

The matrix below needs a signing decision, signing keys, and Windows and macOS machines.

## M1 stages as the Front shows them (mock fixture)

| Stage | Goals (originating Goal) | Approval UI | Assistant and Voice badge | Completion notice |
|---|---|---|---|---|
| Before approval | "Waiting on your approval"; total unchanged | Approve offered | Needs approval | none |
| After write verification, before SLA measurement | "Verified success"; total unchanged | no Approve | Complete (the write is confirmed) | yes, for the write |
| After independent SLA credit | total moves once, only here | none | unchanged | none |
| Measurement withheld | total marked Incomplete, never a new value or zero | none | unchanged | none |
| Accepted but unverified | not verified | no second Approve | Outcome unconfirmed | none |
| Uncertain submission (timeout or 5xx) | unchanged | Approve removed, no retry | unchanged | none |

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
| Sign-out and switch cleanup | Implemented: session, unconfirmed decisions, agent choices, tray counts; Voice turns stop (945479cf2) | Same | Desktop store tests (mock) | none |

## Open gates and their exact dependency

| Gate | State | Dependency |
|---|---|---|
| M1 joined consumer acceptance | NOT RUN | **Algo:** the execution-produced fixture: one normal approved run, one durable receipt, one later independent SLA result credited only to the originating Goal. **Codex:** the Goal confirmation fixture with the sealed `due_by`, and the non-UTC fix. |
| M1 rendered joined run, plus wrong scope, stale result, reconnect and stopped audio on it | NOT RUN | Same fixture, served by a joined Core the Front can reach |
| M2/M3 authenticated acceptance | NOT RUN | **Authorization:** a non-production deployment, test accounts per role, isolated data |
| Installed desktop matrix | NOT RUN | **Decision plus keys:** signing identities and updater keypair. Also Windows and macOS runners. |
| Dev-only script-tag warning | Open, development only | **Front follow-up:** move the inline scripts out of client-rendered trees. Not seen in production mode. |
| FRONT-007 native mobile | Postlaunch | Unchanged. Responsive web is not a substitute. |


## Constraints kept

- Nothing was pushed, deployed, signed or distributed.
- No managed migration, production-secret workflow, live provider, real sign-in or customer data.
- No Core-owned file was changed.
- No automatic write retry.
- FRONT-007 native mobile stays postlaunch.
