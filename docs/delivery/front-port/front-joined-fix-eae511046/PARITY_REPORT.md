# Front and desktop parity on the joined review source eae511046

2026-12-08 UTC. Front owner: Claude. Integration authority: Algo.

The replay ran in a disposable repository with Git hooks disabled. The package's render scripts (`*.cjs`) were not executed. Nothing was pushed, deployed or migrated, and no customer data, live provider, signing or production learning was involved.

## 1. Source parity: PASS

| Check | Result |
|---|---|
| ZIP `gravitre-joined-review-eae511046.zip` | 654,310 bytes, SHA-256 `5271c615a72e8c310c4cdcccde7d4d2e252fe467cadb7e31f5fbee05898a04cc`. Matches. |
| Inner `SHA256SUMS` | 30 of 30 OK |
| Prerequisite | `26d0c76f7bac194ecf0fc8325172ce311cc10fba`, fetched at depth 1 from public GitHub |
| Bundle | `git bundle verify` OK. One head, `HEAD` = `eae511046…` |
| Rebuilt commit | `eae511046a83186aa3c314df85e768d9bacfa416` |
| Rebuilt tree | `222044dee8680ffe4f3712b70cb956cec634da51` |
| Commit order | 105 commits. `git rev-list --reverse` is byte-identical to `ordered-commits.txt`. No merges. |
| File hashes | 305 of 305 OK. The manifest lists exactly the 305 changed paths; none deleted. |
| Worktree | Clean |

**Reconciled Front commits.**
- `00f2f0e` is an ancestor. The commits from `00f2f0e` to `HEAD` are exactly the 14 reconciled Front commits, with the same SHAs as the delivery.
- Across all 105 commits there are no duplicate patch-ids.
- The three older Front commits (`9b852d8`, `3ffe600`, `fee2a2b`) each appear once.
- No Core, backend, migration or CI file changed after `00f2f0e`.

## 2. Functional acceptance: local checks PASS, with one Front defect corrected

The tree under test is identical to `eae511046`; the checkout used for the Front tests has the same commit and tree.

**Core contracts.** Core is byte-identical to `00f2f0e`, where they were checked field for field:
- CR-1 resolve and promote: request fields, 403, 404, 409 and 422, and the `{objectiveId, status}` response.
- CR-3 progress: `linkedRecords`, the run fields, `attributionStatus`, `attributedToObjective`, `actionsAwaitingVerification`, and at most 50 runs with `truncated`.
- CR-7 execute: `Idempotency-Key`, `existing_execution`, `not_replayed`.
- Approvals: decisions are described only by Core's answer, with the batch contract.

The Front uses no `progress.activity` and no per-Play fallback.

**Covered by local tests:**
- Core-authoritative linked records.
- Signed incomplete totals, and measured zero kept apart from unknown.
- Switching workspace or environment, including from another tab, and dropping stale responses.
- Uncertain writes: no automatic retry; not sent, refused, existing and unknown kept apart.
- Desktop:
  - the OS credential store;
  - the deep-link gate in TypeScript and Rust, with narrowed capabilities;
  - workspace-scoped notifications;
  - offline decisions;
  - recovery of unconfirmed approvals.

**Defect found and corrected (Front only).** Core scopes `GET /api/billing/status` by org and environment (`backend/app/routers/billing.py`, confirmed in Algo's `core-role-review.log`). The Front held two copies of billing state that weren't scoped to the workspace:

| Copy | Storage | Key |
|---|---|---|
| The app shell's last-known billing status (`lib/billing-status-cache.ts`) | `localStorage` | user only |
| The plan-required / trial-expired answer (`lib/billing-plan-required.ts`) | `sessionStorage` | none |

After a workspace switch, the remounted shell reread them. One workspace's trial banner, upgrade state or block could appear in another until the fresh status arrived. If that read came back degraded, it stayed indefinitely. The backend still enforced access; the defect was stale content being shown.

The correction is one commit:
- **Base:** `eae511046`.
- **Head:** `7dc89272097a5ae03d3525c8db43d3cd44b6cf4d`, tree `497afc5ac4f0f27ecb6fefe8d2c7221c51b6132a`.
- **Files:** 4, all under `apps/web`: two modules and two new test files.
- **Behaviour:**
  - both copies are stored with the selected org and environment and ignored anywhere else;
  - nothing is stored without a selected workspace;
  - entries saved before the change are ignored.
- **Tests:** 6 of the 7 new tests fail on the old code, and all 7 pass on the correction.

**Test results:**

| Run | Before (`eae511046`) | After (`7dc892720`) |
|---|---|---|
| Web typecheck | 0 errors | 0 errors |
| Web Vitest, full | 353 files passed, 3 skipped; 2,311 tests passed, 4 skipped | 355 files passed, 3 skipped; 2,318 tests passed, 4 skipped |
| Web Vitest, 19 focused files | — | 179 passed |
| Web ESLint, changed files | — | 0 problems |
| Desktop typecheck | 0 errors | 0 errors |
| Desktop Vitest | 43 passed | 43 passed |
| Desktop node tests | 5 passed | 5 passed |
| Rust `cargo test --lib links` | 4 passed | 4 passed (reproduced here; Algo's environment had no Rust compiler) |

The 3 skipped files and 4 skipped tests are skipped in the suite itself, before and after the correction.

## 3. Not run (not claimed as passing)

- Authenticated UI on gravitre.app with real roles, or any real sign-in.
- Plays production acceptance.
- The built desktop app on real Windows or macOS.
- Signed or notarised packaging (not authorized).
- A rendered browser check of the billing correction (unit tests only).
- Algo's mocked-network renders were reviewed as reported, not re-run.

## 4. Missing or incompatible work (Core; routed to Algo)

1. **Enterprise Command Center writes.** `scan`, `dismiss` and `snapshot` check org context but no admin role before using the service-role client. This is Algo's release hold and is Core-owned.
2. **Standalone play starts, evidence play starts and approval decisions.** They accept no idempotency key, and their 409 responses don't return the existing ids. The Front holds the action and reads the result back; it adds no retry.
3. **No single run proves the whole path.** No run yet shows a governed receipt followed by a later independent SLA attestation credited only to the originating Goal.
4. **Goal lifecycle (pause, cancel, complete, archive, revoke).** There is no Core contract for Core-measured goals, so the Front doesn't offer these actions.

## 5. Can the Front lane continue from this source?

Yes, on `eae511046` plus the correction (`7dc892720`). The correction is needed only for billing state across workspace switches. Nothing else in the Front lane is blocked by this source. Release stays blocked by the Core enterprise role check and by the acceptance items in section 3.
