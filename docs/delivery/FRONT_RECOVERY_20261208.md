# Front source recovery, 2026-12-08

Owner: Front (web, desktop, customer-facing Voice UX). This record lists every Front contribution found outside the Front head, what was done with each, and the checks run on the result.

## Base and result

| | Commit | Tree |
|---|---|---|
| Published `development` (= `main`) | `3e489a3d709c3dd3b9482183b60c6b322bc3af8d` | — |
| Front head before recovery (T package) | `30aeb77c3` | `9f28eb07b6bacf76cb0dcb8e6253abb6620e1859` |
| Code head after recovery, where the checks ran | `1ce709f29761b8768096cda728d1ac6d823e430d` | see `recovery-checks/final/head.txt` |
| Recovery head (`front/recovery-20261208`) | the commit that adds this file: on top of `1ce709f29`, this record, its evidence and the reviewed `run-detail` baseline | — |

`30aeb77c3` contains `development`; the merge base is `3e489a3d7`.

## Where we looked

- Every local branch, detached HEAD and worktree in the Front port checkout and the session checkout, including prunable worktrees.
- Stashes: none.
- Uncommitted changes: only the untracked `apps/mobile/src-tauri/gen/schemas` (4 generated files, no source).
- The `cmp` worktree (`6271f6405`): an emptied comparison checkout. All 12,255 entries are deletions, so there is no work in it.
- Published GitHub branches and open pull requests: #634 (`f61379d79`, whose base `7e9dd32c7` is in the head) and the session branch `claude/pensive-edison-wq49yx` (`1fcfb2542`).

## A. Local commits in neither the head nor GitHub: 71

| Class | Count | Disposition |
|---|---|---|
| Code commits patch-equivalent to a commit already in the head | 30 | Already present |
| Delivery copies (docs only) on the session branch | 31 | Published with the session branch |
| Code commits with unique patches | 10 | See below |

| Commit | Content | Decision | Evidence |
|---|---|---|---|
| `08c9edbbc` | Collect the five web test files that never ran | **Recovered** as `da409b91b` | Vitest goes from 2,541 to 2,581 tests; all pass |
| `41f243aec` | DEC-017: one server-side backend resolver | **Recovered** as `52fdff76d` | Its guard test passes; build and browser suite rerun |
| `a2c5cec7c` | DEC-016 Voice turn proxy, L version | Superseded by `5d5172a6f` | L's test against the head: 3 pass; 2 differ only in error wording. The head's loopback stream test asserts the same 502 cases on a real socket |
| `269103a30` | M1 same-run harness, first version | Superseded by Q1/S1/T1 | 6 of 8 files identical; the other 2 grew by about 600 lines in the later harness commits |
| `b78012d38` | Push delivery time | Superseded by `0a7b34bf6` | All 4 files identical in the head |
| `74a867fad`, `8f02f04d1` | Desktop QA separate app | Superseded by `31ecfd596` | T2 desktop QA isolation replaces them |
| `87c114025`, `35609b49a` | FRONT-007 phone app scaffold | **Excluded** | FRONT-007 is postlaunch. The commits remain in local history; they are not published |
| `f27b06bf8` | Merge experiment into candidate `d97b33a49` | Excluded | An integration trial, not a contribution |

## B. Published session-branch code commits the head doesn't contain by patch: 31

These commits are on `claude/pensive-edison-wq49yx` (pushed Dec 6–7). The common-source port (increments 1–3, `FRONT_PORT_4ae2a4bb.md`) carried most of them over in reworked form, so their patches don't match. Each was checked by behavior: its own tests were run against the head, its strings were searched for, or it was cherry-picked to see whether anything remained.

| Commit(s) | Content | Decision |
|---|---|---|
| `c260481a9` | Desktop `gravitre://open` links, notification targets, missing-approval pane | **Recovered** as `1ce709f29`. The head handled `gravitre://` only for sign-in. Adapted: `lib/open-links.ts`, and each build answers only its own scheme (`gravitre-qa://` in QA) |
| `0d1235c78` | Run page: state-aware heading, plain copy, "Step results", AA muted text | **Recovered, remainder** as `402f1cd75` ("Completed work" → "Step results"). Heading, copy and contrast were already reworked in the head |
| `98f7d1b2e` | Never replay a write in another workspace after a membership denial | Behavior already in the head, stricter (`mayRecoverWorkspaceRequest`, `b338f2e54`: no recovery attempt on a write). **Its end-to-end test was recovered**, adapted, as `8d0d304e7`; loosening the guard fails it |
| `da4c72339`, `4d55bdafe`, `41c3c2b1a`, `e2b567129`, `f4c719b59`, `6d7bc4acd`, `569dfcdd3`, `f8857055b` | Objective journey: `/objectives/new`, `/goals/new`, clarify, solution, objective progress page | Superseded by design. The port's rule 1 is one Goal route: nothing links to `/objectives/...` and there is no Objectives navigation, aligned to Core's actual CR-1/CR-3 contract. The head's `goals-redesign` test asserts it. The Goal detail stays pinned at `fee2a2b` |
| `a9f73b3af`, `9a0633762`, `2ca48f265` | Gen 2 Outcome Ledger, Goals overview, My plays | Ported as increments 1–3 (`outcome-ledger.ts`, `goals-overview.ts`, `my-plays`), scoped to the workspace |
| `01a262623`, `e02ea2eac`, `8f386c9dd` | Top recommendations | Ported (`components/plays/top-recommendations.tsx` and its test) |
| `1f4e3bd67`, `ee73a1202` | One Core-authoritative approval receipt | Superseded by R1 (`lib/approvals/approval-receipt.ts`, `decisionReceipt`). The session-branch review test fails only on the reworked page; `approval-batch-contract` is already in the head |
| `2fb5ddbe7`, `b4d119d0e`, `0ad8cb114` | Desktop workspace pinning, OS credential store, offline copy | In the head in stricter form: a session change aborts the action (`DesktopSessionChangedError`); keychain; `CANT_REACH`. `store-workspace-switch` is already in the head |
| `625ffb0fa` | Core 403s are refusals | `core-403-contract` is in the head and passes in its session-branch form |
| `f93b98aaa`, `fd171fe54`, `0ab25f2be`, `8cddf405e`, `c462ca488`, `bf7266096`, `4752d860b` | Goal wording, step names, focus return, accessible names, enterprise admin-only, WCAG, light-mode green | Present: no remaining change on cherry-pick, or the head's tests assert the fixed wording |
| `82c2e2ae4` | Next.js 16.4.5 pin (CesarJr) | Excluded: the head already pins 16.4.5. The only difference is pnpm-generated `libc` lines in the lockfile, and it isn't Front work |

## Not Front, carried as ancestors

The code head is 1,406 commits ahead of `development`. 198 of them are on no GitHub branch: 85 Front (Claude) commits, and 113 Core, integration and owner commits that the Front head is built on (Algo 63, owner 24 + 11 under two author names, Gravitre Integration 12, Codex 3). Among them is the owner's cut-over of CI from 94 workflow files to 12 lanes (`23c794016`, PR 611). The recovery changes none of them. A secret scan of every line the head adds over `development` found no credentials; the only match was a `${{ secrets.* }}` reference in a workflow.

## Checks on the code head `1ce709f29` (tree `c818db9ddb376af2b866af16dc98a67107a5b69b`)

All local, on isolated fixtures: no backend, no Supabase project, no live provider, no hosted sign-in. Logs are in `docs/delivery/front-recovery-20261208/evidence/`. This is local evidence; it doesn't certify M1, M2, M3 or a release.

| Check | Result | Log |
|---|---|---|
| Web vitest | 2,583 passed, 5 skipped (391 files; 388 passed, 3 skipped). T4 had 2,541 | `web-vitest.log` |
| Web `tsc --noEmit` | 0 errors | `web-tsc.log` (empty) |
| Web eslint `--quiet` | 0 errors | `web-eslint.log` (empty) |
| `next build` (16.4.5, Turbopack) | exit 0, BUILD_ID `zEdTxqb3Eh5onxKSTkRjr`, `.next/trace` 180,681 B | `build.log`, `build-id.txt` |
| Journey suite on `next start`: Chromium desktop and Pixel 7 | 178 passed, 1 failed, 51 skipped. The failure is the `run-detail` screenshot baseline, changed on purpose by `402f1cd75` | `j-desktop-chromium.txt` |
| Same, after reviewing that diff (heading and one line of description only) and updating the one baseline | Screenshot baselines 8/8 on desktop Chromium | `j-visual-rerun.txt` |
| Firefox desktop | 62 passed, 8 failed, 45 skipped, the same as T4: the 8 are screenshot cases with no per-engine baseline. Candidate baselines were not kept | `j-desktop-firefox.txt` |
| WebKit desktop | 62 passed, 8 failed, 45 skipped, the same as T4 and for the same reason | `j-desktop-webkit.txt` |
| Accessibility (axe-core, WCAG 2.2 A/AA) | Included in the journey runs above; no violations on any engine | journey logs |
| Desktop vitest | 110 passed (101 in T4, plus 9 from the recovered open-links work) | `desktop-vitest.log` |
| Desktop node tests | 11/11 | `desktop-node.log` |
| Desktop `tsc -b` | 0 errors | `desktop-tsc.log` (empty) |
| Desktop `cargo test` (all) | 7/7 | `desktop-cargo.log` |

Not run, and why:

- Signed and installed desktop builds, and Windows or macOS runs: no signing identities or devices here.
- Authenticated UI on gravitre.app, Plays production acceptance, `/health` alignment: these need production credentials, a deploy and `workflow_dispatch`. None are authorized here.
- Backend pytest and integration smoke: this recovery changes no Core code. The recovered commits touch `apps/web` and `apps/desktop` only.

## Development integration: not done; for Algo

- `development` is at `f0e2081b7` (tree `efb3b6bc3606456bc5783faeef77250f12034d61`): `3e489a3d7` plus Core intakes #635 and #636. Core intake #637 is open. Each intake says "Algo owns acceptance and merge into development". `main` is unchanged at `3e489a3d7`.
- The Front head can't go to `development` as it is. It is built on about 1,400 commits of Core lineage that `development` hasn't accepted, and Core's own intake sources (`8d52ead2e`, `41297d802`, `cc858ef84`, …) aren't in that lineage. Integration needs Algo to sequence a Core baseline that both sides share.
- **Live defect on `development` and `main`:** after a membership 403, `apiFetch` replays the request in the recovered workspace, writes included. The recovered test shows a denied POST replayed in workspace B that succeeds (200 where 403 is expected). The Front head doesn't have this defect: `mayRecoverWorkspaceRequest` allows only unpinned reads.
- **Proposed first Front intake:** `26d6c83aa`, a cherry-pick of `98f7d1b2e` onto `f0e2081b7`. It changes `apps/web/lib/fetcher.ts` (only GET and HEAD are replayed) and adds `org-membership-write-no-replay.test.ts`. On that candidate: web vitest 2,009/2,009, `tsc` 0, eslint 0 on the changed files, all run with the port's pinned `node_modules`. It is not pushed: no branch other than the session branch is authorized, and Algo hasn't accepted it.
- Other recovered commits don't apply to `development` without the Core lineage: DEC-017 conflicts in `backend-proxy.ts` and `voice-api-proxy.ts`, and desktop open links conflicts in `store.tsx` and `Approvals.tsx`.
