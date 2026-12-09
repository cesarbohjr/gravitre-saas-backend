# Gravitre Front reconciliation package: remaining Front work on 00f2f0e

For Algo, through the founder. This folder is all the Front work not yet in the accepted common source. It doesn't depend on any private link or on the sending session's files.

- **Base (prerequisite):** `00f2f0e00aae9228bfaae2d019d359a379e2891a`, tree `98ddafe9368ae7d8544bc801fd906cd26c59867e`.
- **Head:** `eae511046a83186aa3c314df85e768d9bacfa416`, tree `222044dee8680ffe4f3712b70cb956cec634da51`.
- **Branch in the bundle:** `front/reconcile-00f2f0e`.
- **Scope:**
  - 14 commits, 84 files (30 new, 54 modified, 0 deleted);
  - 5,412 insertions and 698 deletions;
  - only `apps/web` and `apps/desktop` change, with no Core, backend, migration, CI or deployment files.
- **Not done:** nothing was pushed, deployed, migrated or signed.

`RECONCILIATION_LEDGER.md` accounts for every Front change: the 13-commit delivery, the 54 commits on the published branch, and the local commits. It marks each as integrated, equivalent, superseded or delivered. It also covers the Core contract check, the missing Core dependencies and the unsupported Goal lifecycle actions.

## What this package contains

- Commits 1–10 are earlier delivery commits 4–13, rebased onto `00f2f0e`.
  - Each patch is identical to the original (same `git patch-id --stable`).
  - The earlier delivery's commits 1–3 are already in `00f2f0e` as `9b852d8`, `3ffe600` and `fee2a2b`. They are not repeated.
- Commits 11–14 are Front fixes from the published branch that were missing from `00f2f0e`. Ledger section D explains each.

| # | Commit | Tree | Subject | Origin |
|---|---|---|---|---|
| 1 | `11e1fed05` | `31aca095` | Gen 2 Goals overview | `1e3784889` |
| 2 | `5096204b3` | `e5423143` | Signed incomplete totals, unsuccessful outcomes | `01082023c` |
| 3 | `74b6fb787` | `54a38429` | Overview never counts an incomplete total as moved | `a99f524e0` |
| 4 | `4f8ec1632` | `11decaeb` | Gen 2 My plays | `784edf75b` |
| 5 | `b0337cd46` | `5f86bf70` | Top recommendations | `f9b1a8ad3` |
| 6 | `35ee33f14` | `ff97b2a9` | Scope remaining Plays, evidence and goal reads and writes | `33dc02802` |
| 7 | `27eec0f5b` | `0444c965` | Uncertain-execution repair | `de7f401a1` |
| 8 | `b837e2cd0` | `e77d2dbd` | Workspace and environment boundary | `bb7618c96` |
| 9 | `0f0c7aa2b` | `12f25729` | Desktop safe links, offline, recovery, update policy | `8e63d8b3a` |
| 10 | `0e8eb354e` | `3a497c77` | Rust link gate, capabilities, link notice | `6934f6a49` |
| 11 | `e5a936243` | `f1c623a2` | Goal wizard no longer says an approved plan is running | `55e9b9d68` |
| 12 | `a08a46624` | `2b69aa97` | Goal detail lists objective plan steps by name | `fd171fe54` (Front half) |
| 13 | `8a0f8f827` | `9a173523` | Active risks card stops loading forever | `c462ca488` (Front half) |
| 14 | `eae511046` | `222044de` | Label-in-name: search, Ask Gravitre, workspace switcher | `8cddf405e`, `0ab25f2be` |

Full SHAs are in `ordered-commits.txt`.

## Replay

**Prerequisite:** a clone that contains `00f2f0e`.

**Option 1, the bundle:**

```
git fetch gravitre-front-00f2f0e-to-eae511046.bundle front/reconcile-00f2f0e:refs/front-delivery/reconcile
```

**Option 2, the patches,** on `00f2f0e` or a later commit of the review lineage:

```
git am patches/*.patch
```

**To check everything:** `./verify.sh /path/to/clone [later-commit]`. It checks:
- `SHA256SUMS`;
- the base commit and its tree;
- the bundle's prerequisite, head, tree and commit order;
- that only `apps/web` and `apps/desktop` change;
- every pre-image at `00f2f0e` (from `files.sha256`);
- the patch series' tree;
- every post-image.

With a second argument, it also checks the pre-images on that commit and replays onto it. Every step runs in temporary worktrees and under a temporary ref.

**Verified by the sender.** In a clean clone built from Algo's `00f2f0e` review package, `verify.sh` passed every check.

## Rollback

The package only adds commits on top of `00f2f0e`. Rolling back means not merging `refs/front-delivery/reconcile`, or resetting the integration candidate to its previous head. There are no migrations or data changes to undo.

## Test results

All runs were on head `eae511046`; see `evidence/test-results.txt`.

| Check | Result |
|---|---|
| Web typecheck | 0 errors |
| Web ESLint | 0 errors. Every warning in the changed files was already in `00f2f0e`, and those files now have fewer. |
| Web Vitest | 353 files, 2,311 tests pass, 4 skipped |
| Desktop typecheck | 0 errors |
| Desktop Vitest | 6 files, 43 tests pass |
| Desktop node tests | 5 pass |
| Rust `cargo test --lib links` | 4 pass |

**Not run:**
- authenticated UI on gravitre.app with real roles;
- Plays production acceptance;
- the built desktop app on real Windows or macOS;
- signed packaging (not authorized);
- a rendered browser check of commits 11–14 (unit tests only).

## Relation to the earlier archive

`gravitre-front-delivery-6934f6a49.tar.gz`: 5,080,153 bytes, SHA-256 `24150a14620784df29b12f1e48d03267881b0e6d3d1aefbe65036af1a16b3874`. It is the record of all 13 commits from `4ae2a4bb`.

This package replaces it for integration on `00f2f0e`. The two agree exactly: after commit 10 here, all 82 post-images from the earlier archive match.

## Files

| File | Bytes | sha256 |
|---|---|---|
| `gravitre-front-00f2f0e-to-eae511046.bundle` | 120618 | `911bb3895a37f05421bb071d2bf8dab0ece86c491f0f0b576af30e66649ffe89` |
| `patches/0001-feat-goals-Gen-2-Goals-overview-on-CR-1-CR-3-scoped-.patch` | 100281 | `0da1e722afd8d9ad9d82a66fdf114907ab9860ca8bacd89039a8634c07c89bd0` |
| `patches/0002-fix-goals-signed-incomplete-totals-and-unsuccessful-.patch` | 26761 | `6573fee9bfe620fa53698822eaea09f13c668c97df2389c2971a324394b5e38e` |
| `patches/0003-fix-goals-overview-never-counts-an-incomplete-total-.patch` | 8320 | `2160ae1befc7476eb3a369ffd2b97b185ee36d2ce8f1883e7938ebabe9bc8363` |
| `patches/0004-feat-plays-Gen-2-My-plays-on-the-candidate-Plays-pag.patch` | 48917 | `ed458ed89c723c6d49c3b95999950fca29cac43a2ea9d8c772087e2620e45112` |
| `patches/0005-feat-plays-Top-recommendations-on-the-candidate-Play.patch` | 78092 | `826054fe17e84a9adb296c204ebb1d3794ad250c5633cfb1298891dc2addadff` |
| `patches/0006-Front-bind-remaining-Plays-evidence-and-goal-reads-a.patch` | 33913 | `3c0188dfa5494fed9beb7a12bb06f24e7233c3fc15d108e09eeea6e50d27b1eb` |
| `patches/0007-Front-never-present-an-uncertain-write-as-a-confirme.patch` | 39434 | `cdd8701ec47bcb89393955c8b5751797fa4cea8b32cfd33e06f286e5b4abe149` |
| `patches/0008-Front-drop-and-remount-workspace-data-on-any-org-or-.patch` | 17373 | `ed9486ef1546a530bc71650a7d8d33244e182bf9804ee8aebfa3c8b5c8ea9152` |
| `patches/0009-Desktop-safe-links-offline-decisions-unconfirmed-app.patch` | 38606 | `4a5d10a668c0a785361c347e9f7574c120b75c7db01a005866634d5214cf241c` |
| `patches/0010-Front-native-link-gate-narrower-desktop-capabilities.patch` | 19675 | `95340599c4d61b4a38335a4a621deb404ebc365a1aab8b002f70c938e4c3f435` |
| `patches/0011-fix-goals-the-goal-wizard-no-longer-says-an-approved.patch` | 7042 | `729cf772ae5773e63aa5f9ec513a79c028063e7c51302dd3182f1bd2a27379c7` |
| `patches/0012-fix-goals-Goal-detail-lists-objective-plan-steps-by-.patch` | 6495 | `8ff20fd55e029fa4529b6c02cebc8106db34f6479e8785e1ce1be389277449d5` |
| `patches/0013-fix-enterprise-Active-risks-card-stops-loading-forev.patch` | 4791 | `efbc361502071eac8cbb01b4cc68937d07105888f840247e940887a8690fddbd` |
| `patches/0014-fix-a11y-names-of-the-search-Ask-Gravitre-and-worksp.patch` | 8970 | `26ce77b12b6647ddbc1657c4487de0abad31d6dee839f88138da3ec46ca0e029` |
| `files.sha256` | 13109 | `a15669a4594c3e89f58a2b57460960f77b29787987034b9ca5f4b0fb7e54077a` |
| `ordered-commits.txt` | 2242 | `27fa518b9e6a6ace8742795975d3936396ac0bd06aff09799a0f77e8a8b28b94` |
| `verify.sh` | 3510 | `2c5f3f27acabe2f49b3b22a33c1d46c3f4ca1e6912a275a1b5a391a853470fba` |
| `RECONCILIATION_LEDGER.md` | 14606 | `e92c20fe8886dee854a48b7879b84778f4cde847fd660310529ed29c4dc48e0c` |
| `evidence/test-results.txt` | 1153 | `6d0e1839df92c2647c3ecab207510ecccceae8656f93bdb50469ea3445fee7a1` |

`SHA256SUMS` covers every file in this folder except itself.
