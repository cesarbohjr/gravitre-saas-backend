# Front handoff on private review 252616b

- **Owner:** Front (web, desktop, customer-facing Voice)
- **For:** Algo, the integration authority. Codex owns Core.

This package does not claim M1, M2 or M3. Joined, authenticated and installed evidence are all **NOT RUN**; the blockers are listed below. Nothing was pushed, deployed, signed or migrated. No real sign-in, live provider, customer data, production-secret workflow or new repository was used. `fee2a2b` stays pinned.

## Identity

| | |
|---|---|
| Base | `252616b1a5363e564aa4498768f04fedbf00a1b7` (tree `ca76414a67fe5a0de942c73f8e27878e90e86c2b`), the private review that already includes my Prompt-3 fixes |
| Head | `4020009cfef763e8dbff62c2d7d0ad22f48232db` (tree `3372b1a206eb194c0337a3f284322ef2542366e6`) |
| Commits | 4, in `ordered-commits.txt`; the same 4 are in `patches/` |
| Scope | 12 files, all under `apps/web/`, `apps/desktop/` or `e2e/front-journey/`. No Core, migration, CI or lockfile change. |
| Bundle | `gravitre-front-252616b-to-4020009cf.bundle`, branch `front/p4-252616b`. Its prerequisite is 252616b. |
| Hashes | `files.sha256` lists the pre- and post-image SHA-256 of every changed path (`-` means absent). |

To check everything, run `./verify.sh <clone containing 252616b>`. It checks:
- the checksums, the base tree and the bundle;
- the head, the tree, the commit count and order, and the scope;
- all 12 pre-images, the patch tree, and all 12 post-images.

**Intake of 252616b** (`evidence/parity/intake-252616b.txt`): I replayed it from 9817f25e.
- 22 delta commits and 139 commits in all, in order.
- 359 of 359 file hashes match; 0 deletes.
- The 25 files from my previous handoff are byte-identical at 252616b.

## Ordered commits

| # | Commit | Change |
|---|---|---|
| 1 | 8b682c30f | **Desktop: agent choice per workspace.** Ask, Voice and Quick Ask read the chosen agent per workspace and environment. See the table below. |
| 2 | 621552e7c | **Web: M1 consumer view.** Builds what Goals, Approve and the assistant (shared by Voice) show for one run from Core's progress response, execute answer and `task_state`, and checks the M1 rules across stages. |
| 3 | 4e9243f82 | **Web: exact responsive cases.** Eight customer-facing pages at 375, 768, 1024, 1280 and 1440 px. |
| 4 | 4020009cf | **Web: production-server runs.** The rendered checks answer Vercel-edge analytics paths (`/_vercel/*`) with an empty script under `next start` and record each one. |

**Desktop agent choice (commit 1)**

| Case | What happens |
|---|---|
| After a switch | The new workspace uses its own choice, or the default agent if it has none. |
| Stored choice not among Core's agents for the workspace | Falls back to the default agent. |
| Sign-out | Every choice is forgotten. |
| Old computer-wide value | Dropped, not assigned to a workspace. |
| Late account, agent-list or role answer from the previous workspace | Dropped. Before this fix, a late role answer could switch on approve controls in the new workspace. |

**M1 consumer view (commit 2):** a fixture's provenance must be either `mock` or `joined`.

## Evidence, split by kind

### Mock (Front-made fixtures, no Core)

| Check | Result | File |
|---|---|---|
| M1 consumer view: before approval, after write verification but before SLA, after independent SLA credit, measurement withheld, accepted but unverified | **PASS**: 10 passed | `evidence/tests/web-m1-and-outcome-tests.txt` |
| M1 rule negative cases: credit in another Goal, run listed in a second Goal, duplicate listing, credit before verification, double credit | **PASS**: every rule catches its broken variant | same |
| Joined M1 case (`M1_JOINED_FIXTURE`) | **SKIPPED**: no execution-produced fixture yet | same |
| Desktop agent choice through the real store and the AgentChip picker, with Core answers mocked per `x-org-id` | **PASS**: 6 of 6. Negative control on the old code: 5 of 6 fail. | `evidence/tests/desktop-vitest.txt`, `evidence/negative-controls/desktop-agent-choice-old-code.txt` |
| Desktop suite: tsc, Vitest, node tests | **PASS**: tsc exit 0, 56 of 56, 5 of 5. Rust is not rerun: no Rust change. | `evidence/tests/desktop-*.txt` |
| Web `tsc --noEmit` | **PASS** (exit 0). The full web Vitest suite is not rerun: the web change is one new library and its test, neither imported by a page. The last full run (2387 passed, 0 failed) is on identical Front sources. | `evidence/tests/web-tsc.txt` |

### Local rendered (isolated fixtures, no backend)

The runner is the browser the lockfile pins, which earlier runs did not use (details in `evidence/runner/pinned-runner.txt`):
- Playwright 1.61.1 with Chrome for Testing **149.0.7827.55** (revision 1228), including the headless shell.
- Earlier local runs used the preinstalled Chrome 158, so they were not pinned-browser runs.
- Ubuntu 24.04.5, Node 22.23.5, 4 cores.

| Run | Result | File |
|---|---|---|
| Production server (`next start`, production-mode build with fixture pages on), full journey plus responsive cases | **PASS**: 63 passed, 0 failed. 43 skipped by design: the 40 responsive cases run only in the desktop project, and 3 cases are viewport-specific. | `evidence/rendered/journey-prod-pinned.txt`, `junit-prod-pinned.xml`, screenshots |
| Production server, responsive cases alone | **PASS**: 40 of 40 | `evidence/rendered/responsive-prod-pinned.txt` |
| Dev server, full journey plus responsive cases | 60 passed, **3 failed**, 43 skipped. All 23 earlier journey cases pass. The 3 failures are a development-only React warning; see the finding below. | `evidence/rendered/journey-dev-pinned.txt` |
| Production-mode build with fixture pages on | **PASS**: exit 0, 114 s, peak sampled RSS about 4.7 GB, 427 of 427 pages, 514 `.nft.json` trace files | `evidence/build/` |

**Finding:** on the dev server only, about 1 in 4 page loads logs React's "Encountered a script tag while rendering React component".
- It happens on any page and at any width.
- No hydration or runtime error comes with it.
- The production server never logs it in 80 cases.
- It comes from an inline script (the fixture layout's bootstrap or `next-themes`) being rendered on the client.

It is reported as a failure, not filtered. The probe is in `evidence/runner/script-tag-warning-probe.cjs`.

### Joined (Algo's execution-produced fixture): NOT RUN

When Algo supplies the fixture, run this from `apps/web` on 4020009cf:

`M1_JOINED_FIXTURE=<path> npx vitest run __tests__/gravitre/m1-consumer-view.test.ts`

The fixture format is `M1Fixture` in `lib/m1-consumer-view.ts`. It holds one `runId` and `originatingGoalId`, and one stage per moment, each with:
- Core's `goals` progress response, keyed by Goal id;
- the `executeResponse`, once approved;
- `taskState`, including `lifecycle_envelope`;
- the `scope` (org and environment).

The rules it checks at every stage:
- The run appears once, and only in its originating Goal.
- A total moves once, only in that Goal, and only after the run is verified.
- A withheld measurement reads as incomplete, never as a value or zero.
- Approve is offered only while an approval is pending.
- Completion is announced, and the badge says Complete, only when Core confirms the result.

**Still needed for joined M1 Front acceptance:** the same run shown in the rendered UI on a joined server, plus these cases tested against it:
- wrong workspace or environment;
- a stale result;
- timeout and reconnect;
- stopped audio.

Each of these is covered today only by local evidence:
- workspace-switch specs;
- the approve-uncertain rules and Voice wiring;
- the playback fence and its tests.

### Authenticated: NOT RUN (plan below)

### Installed desktop: NOT RUN (matrix below)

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
| Sign-out cleanup | Implemented: session, unconfirmed decisions, agent choices, tray counts | Same | Desktop store tests (mock) | none |

## Open gates and their exact dependency

| Gate | State | Dependency |
|---|---|---|
| M1 joined consumer acceptance | NOT RUN | **Algo:** the execution-produced fixture: one normal approved run, one durable receipt, one later independent SLA result credited only to the originating Goal. **Codex:** the Goal confirmation fixture with the sealed `due_by`, and the non-UTC fix. |
| M1 rendered joined run, plus wrong scope, stale result, reconnect and stopped audio on it | NOT RUN | Same fixture, served by a joined Core the Front can reach |
| M2/M3 authenticated acceptance | NOT RUN | **Authorization:** a non-production deployment, test accounts per role, isolated data |
| Installed desktop matrix | NOT RUN | **Decision plus keys:** signing identities and updater keypair. Also Windows and macOS runners. |
| Dev-only script-tag warning | Open, development only | **Front follow-up:** move the inline scripts out of client-rendered trees. Not seen in production mode. |
| FRONT-007 native mobile | Postlaunch | Unchanged. Responsive web is not a substitute. |

## Environment change made in this session

`cdn.playwright.dev` was blocked by this session's network policy, so I proposed, and the user approved, a new personal cloud environment named `gravitre`.
- It allows that host only.
- It is used only to download the pinned browser.
- It needs no secrets.
- The Default environment is unchanged.
