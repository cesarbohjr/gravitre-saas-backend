# Front handoff: Prompt 3 on the joined review 9817f25e

- **Owner:** Front (web, desktop, customer-facing Voice)
- **For:** Algo, the integration authority

This package replaces the M1 package (head 628be5880). The M1 package's five commits are the first five here, unchanged.

Nothing was pushed, deployed, signed or migrated. No real sign-in, live provider, customer data or production-connected workflow was used. The seven Front commits already integrated were not replayed.

## Identity

| | |
|---|---|
| Base | `9817f25eb1ff0ad5c4c47c0811a0d489951f8e1f` (tree `6ea1e6f1a1d8c3f9341031ed945fd305e2a000b6`) |
| Head | `156dbee328191706e8badcbf84b66be3e20df484` (tree `a40fd703a57944cefde8b70c94b19c30729d5125`) |
| Commits | 12, in `ordered-commits.txt`; the same 12 are in `patches/` |
| Scope | 25 files, all under `apps/web/`, `apps/desktop/` or `e2e/front-journey/`. No Core-owned file is touched. |
| Bundle | `gravitre-front-9817f25e-to-156dbee32.bundle`, branch `front/m1-9817f25e`. Its prerequisite is 9817f25e. |
| Hashes | `files.sha256` lists the pre- and post-image SHA-256 of every changed path (`-` means absent). |

To check everything: run `./verify.sh /path/to/clone-with-9817f25e`. It uses a temporary ref and worktree and changes no branch. It checks:
- the checksums, the base tree and the bundle;
- the head, the tree, the commit count and order, and the scope;
- all 25 pre-images, the patch tree, and all 25 post-images.

**Parity** (`evidence/parity/`): the replay was redone today in a fresh clone.
- HEAD is 9817f25e with tree 6ea1e6f1.
- `26d0c76f..9817f25e` holds 117 commits.
- Archive `SHA256SUMS`: 18 of 18 OK.
- File hashes: 332 of 332 OK.
- The working tree is clean.

## Ordered commits

| # | Commit | What changes for the person using it |
|---|---|---|
| 1 | f7684f553 | Admin controls appear only when the org Core resolved for `/api/auth/me` exactly matches the selected workspace. A missing or stale selection shows no controls. |
| 2 | 4fd6fc9b2 | The admin check re-reads the selection on a same-tab or cross-tab change. |
| 3 | 25bed3b7d | Focus stays in place when a refused admin control disappears. |
| 4 | cf466394e | The mobile 403 toast settles clear of the bottom nav. Measured at rest, including on a notched phone with a slow CPU. |
| 5 | 628be5880 | Provider logos no longer come from Google's favicon service (privacy). |
| 6 | 3fb6b4ccd | The admin check reads the same stored selection the fetcher sends as `x-org-id`, instead of a cache that can lag behind it. |
| 7 | cf87bd20c | Rendered same-tab, cross-tab, environment-switch and stale-response checks. |
| 8 | f7ae165f0 | The assistant badge says Complete only for a confirmed result. Otherwise it shows Outcome unconfirmed, Partially complete, Did not complete or Cancelled. |
| 9 | 3fca782b6 | A stopped or replaced spoken reply never starts playing late. |
| 10 | 280f92743 | Approve follows Core's answer and its lifecycle envelope. See the next table. |
| 11 | e8c941895 | Desktop assignment approve, reject and pause: offline, no-answer and sign-out handling. See the table after that. |
| 12 | 156dbee32 | Test-only lint fix in the playback test. |

**Approve in the assistant (commit 10)**

| Case | What happens |
|---|---|
| Core confirms the result | Success toast and "Task completed" notification. These appear for no other case. |
| Accepted, verifying, failed, cancelled or partial | Each says so. A failure never falls back to "Done.". |
| Timeout, lost connection or 5xx | Says the result is unconfirmed and removes Approve. Nothing is retried. |
| Core refuses | Shows Core's reason and keeps Approve. |
| 409 | Points to the existing request. |
| The person switched conversations before the answer came | The answer is not written into the new thread. |

Voice changes in the same commit:
- Speaking over a recovery reply stops it.
- The live session ends on a conversation switch.
- A turn from a conversation the person has left stays out of the open thread.
- Core's task state is reloaded after each voice turn.

**Desktop assignments (commit 11)**

| Case | What happens |
|---|---|
| Offline | Nothing is sent, and the person is told so. |
| No answer from Core | The decision is kept as unconfirmed for that workspace and environment and is never retried. Core's assignment list settles it, reported as Core's status, not as "your decision". |
| Sign-out | Every unconfirmed entry is cleared and the tray counts are reset. |

## Evidence: pass, fail, skip

All results were produced on this runner:
- Ubuntu 24.04, Node 22.23.5, 4 cores, 16 GB.
- Chrome for Testing 158.0.8127.88 with Playwright 1.61.1.

**Test runs**

| Check | Result | File |
|---|---|---|
| Web Vitest, full suite | **PASS**: 2387 passed, 4 skipped (already skipped), 0 failed. 364 files. Run at commit 11. Commit 12 only rewrites one test file, and that file was rerun: 3 of 3 pass. | `evidence/tests/web-vitest-full.txt` |
| Web `tsc --noEmit` | **PASS** (exit 0) | `evidence/tests/web-tsc.txt` |
| ESLint on every changed TS/TSX file | **PASS**: 0 errors. 18 warnings, all pre-existing; 15 of them are in `ai-workspace.tsx`, and that file's count is unchanged. | `evidence/tests/web-eslint-changed.txt` |
| Desktop `tsc` | **PASS** | `evidence/tests/desktop-tsc.txt` |
| Desktop Vitest | **PASS**: 50 of 50, 8 files | `evidence/tests/desktop-vitest.txt` |
| Desktop node tests | **PASS**: 5 of 5 | `evidence/tests/desktop-node-test.txt` |
| Desktop Rust (`cargo test --lib`) | **PASS**: 4 of 4 | `evidence/tests/desktop-rust.txt` |
| Rendered journey (desktop and mobile Chromium, local fixtures) | **PASS**: 23 passed, 3 skipped by viewport. The toast test is mobile only. The two environment-switch tests are desktop only, because the environment control is in the desktop top bar. | `evidence/tests/journey-full.txt`, `evidence/rendered/` (18 screenshots, junit) |

**Build**

| Check | Result | File |
|---|---|---|
| `next build`, production, placeholder env | **PASS**: exit 0, 109 s wall, peak sampled RSS about 3.9 GB. 427 pages. Output file tracing finished: 514 `.nft.json` files plus `next-server.js.nft.json`. | `evidence/build/` |
| `next start` smoke | **PASS**: `/login` 200. `/plays`, `/goals` and `/ai` return 307 to `/login`. `/illustrations/hero-plays.svg` 200. | `evidence/build/next-start-smoke.txt` |

**Negative controls**

Each control puts the old code back and confirms the new tests fail on it.

| Control | Failures on old code |
|---|---|
| Admin check reading the cached org | 4 |
| Approve with the old semantics | 12 of 13 |
| Voice wiring on the old workspace | 5 of 8 static |
| Desktop old Assignments view | 3 of 5 |
| Desktop old sign-out | 1 of 2 |
| M1 controls: fail-closed, focus, toast offset, favicons | in `evidence/negative-controls/` |

**Labels for this evidence**

- Everything above is **local**: mocked Core responses or isolated fixtures.
- The Voice wiring tests are **static source guards**, plus a unit test of the routing helper. No test renders the full AI workspace.
- None of it is joined or production evidence.

## M1 consumer acceptance

- **Joined same-run evidence: NOT RUN.** Algo has not supplied the same-run fixture: one run carried through Core's joined Goal, approval, action and outcome routes.
- **Local mocked coverage:** labelled separately in the journey and unit tests.
  - Goal ledger states: pending, declined, uncertain, measured zero, signed incomplete.
  - Assistant presence and runtime states.
  - Approve outcomes.

Once Algo supplies the fixture, the planned joined check runs two comparisons against it:

1. The run's state on Goals and the assistant's badge and approve receipt for the same run.
2. An interrupted voice turn, checked to confirm it does not change the reported action state.

## Open gates and their exact dependency

| Gate | State | Exact dependency |
|---|---|---|
| M1 joined consumer acceptance (Goals = Voice = approve receipt for one run) | NOT RUN | **Algo:** the same-run fixture. That is one run id, plus the Core route responses that read it: Goal ledger, conversation `task_state.lifecycle_envelope`, and the execute answer. |
| Admin affordance against a real session | NOT RUN | **Authorization:** a real admin and non-admin sign-in on a non-production deployment of this head. Core's `require_admin` (`backend/app/auth/dependencies.py:371-376`) is assumed unchanged. |
| Signed-out platform admin with no selected org | Front shows no controls (fail closed) | **Core:** `require_admin` refuses when `org_id` is None, even for a platform admin. Front copies that rule; it does not invent its own. A platform-admin path with no org needs a Core decision, routed to Algo. |
| Revoked or expired desktop companion session shown as such | Not shown, by design | **Core:** no revocation endpoint or signal exists (`companion_auth.py`). Front invents no revoked or expired state. |
| Settling an unconfirmed assignment decision with who decided | Only Core's status is reported | **Core:** `/api/agent-jobs` returns no decider or decision record, so Front can't say "your decision was applied". |
| Per-run outcome measurement in the assistant | Not shown | **Core:** no per-run measurement exists. The assistant shows the lifecycle stage only. |
| FRONT-004/005 production acceptance | NOT RUN | **Authorization:** the Plays production acceptance workflow and production secrets. A human must dispatch it. |
| FRONT-006 updater, install and update | Advisory version check only | **Decision plus keys:** a release-signing decision, a Tauri updater public key, and Windows and Apple signing identities. See the desktop matrix. |
| Desktop agent choice per workspace | Global per computer (`prefs.agentId`) | **Front, not done in this package:** a local follow-up. |
| Native mobile (FRONT-007) | Postlaunch | Unchanged |

## Desktop install, update and uninstall evidence (FRONT-006)

These facts come from `apps/desktop/src-tauri/tauri.conf.json`, `Cargo.toml` and `src/lib/update.ts`:
- Version 0.4.1 and identifier `app.gravitre.desktop`.
- Bundle targets `all`; `createUpdaterArtifacts: false`.
- No updater plugin.
- Windows `certificateThumbprint: null`; no macOS signing identity or notarization settings.
- Credentials are stored in the OS credential store through `keyring` (`secret_get`, `secret_set`, `secret_delete`).

None of the rows below was run: this runner is Linux, and no signing is authorized.

| Scenario | Windows (NSIS or MSI) | macOS (dmg or app) | What proves it | Blocked by |
|---|---|---|---|---|
| Fresh install | Unsigned installer; SmartScreen warns | Unsigned app; Gatekeeper blocks without an override | Installer log, first launch, deep link `gravitre://` registered | Windows code-signing certificate; Apple Developer ID plus notarization |
| Sign-in credential storage | Windows Credential Manager | Keychain | `secret_get` after a restart; no token in local storage | none to test (local) |
| Update to a newer build | Manual reinstall over the old one. The app only says a newer version exists. | Same | Version shown after reinstall; session kept | Updater decision, updater keypair, `createUpdaterArtifacts: true`, published `latest.json` |
| Rollback to an older build | Uninstall, then install the older build. No downgrade guard. | Replace the app bundle | Older version runs; stored session still valid or cleanly re-asked | Same as update; a downgrade policy decision |
| Invalid signature | Not enforceable today: no updater means no signature check | Same | With an updater: a tampered `latest.json` signature is refused and the current build is kept | Updater public key in config; signed artifacts |
| Uninstall | Removes the app. Credential Manager entries and the WebView2 data folder remain unless removed. | Removes the app. Keychain items and `~/Library` WebKit data remain. | List of what remains after uninstall | A product decision on clearing credentials at uninstall (an NSIS hook on Windows; macOS has no uninstaller) |
| Sign-out cleanup | Implemented here: unconfirmed decisions cleared, tray reset, stored session cleared | Same | `store-sign-out.test.tsx` (local) | none |

## Integration

The branch is a fast-forward from 9817f25e:
- `git fetch <bundle> front/m1-9817f25e:refs/front-delivery/p3-9817f25e`, then `git merge --ff-only refs/front-delivery/p3-9817f25e`;
- or `git am patches/*.patch` on 9817f25e.

Route any Core contract question to Algo.
