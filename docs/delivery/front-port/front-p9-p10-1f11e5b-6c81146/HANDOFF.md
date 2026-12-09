# Front handoff: P9 and P10 as one package (from P8 head 1f11e5b42)

Release status: **open**. This package claims none of M1, M2 or M3. `fee2a2b` is unchanged.

This replaces the separate P9 and P10 packages, so P11 (already delivered, not resent) can be applied on top. It contains the same five commits, unchanged, and starts from P8's head, which Algo already has.

| | Commit | Tree |
|---|---|---|
| Base: P8 head | 1f11e5b427e8d0c63a5e1ca1d8dd523dcc0bf3be | 88b388ec880b79be23b30d7226e6ef989b3efbe9 |
| 1 (P9) | 999875209e17dc6dd44793f5b12fa9c4c6bb9405 "Trust & Safety: no second decision after an unconfirmed answer" | 353630e3f11a115e089a0feaeb5c688f2cdf8c89 |
| 2 (P9 head) | 61015430f1c09f3f936393d9fcc159c8bc70bcb8 "Runs: no second approval decision after an unconfirmed answer" | 32599ed8664dcbc069ba4fb763b8427cd3a21a17 |
| 3 (P10) | 27a40ac58f45e143872c14d5adc44036b84dee74 "Assignments: decisions keep Core's answer and their workspace" | c09da8631abbe443ccb5a40111bdba219d933420 |
| 4 (P10) | 13f40e145aed266ad864b5683e0432c694f71449 "Home: the quick Approve reports Core's answer" | 679a6ddb929e03c0f5841bdbb809ce35cc274613 |
| 5 (head, P10 head) | 6c81146f10cc74ce2779c24dd9952babb5048841 "Approvals: a failed refresh after Core's answer isn't an unconfirmed decision" | f6fdb9141fa928d5f3287453d93775a98955c9e6 |

- **Five commits, 15 files**, all in `apps/web` and `e2e/front-journey`. Pre- and post-image hashes are in `files.sha256`.
- **Verify:** `./verify.sh /path/to/clone-with-1f11e5b42`. It changes no branch.
- **If your base isn't exactly `1f11e5b42`:** `./check-preimages.sh /path/to/checkout` lists, file by file, whether your checkout matches this package's starting point. It needs neither the commit nor git. A file reported as `DIFFERS` is where the bases disagree; send that list and I'll rebase onto your base.
- **Order:** P7 → P8 → this package → P11 (`50c6be011`, base `6c81146f1` = this package's head).

## What it closes

**The rule:** when an approval decision or a push-like write gets no answer from Core, nothing is retried and no second decision is offered. A refusal Core answered stays a refusal.

| # | Surface | Proof |
|---|---|---|
| P9 R1 | One shared rule, `lib/approvals/unconfirmed-decisions.ts`; the Approvals page uses it | P6's rendered approval spec still passes |
| P9 R2 | Trust & Safety queue (including a toast action created before the decision) | Unit: 4 + 1 fail before, pass after |
| P9 R3–R4 | Run page: execute, in-graph single and batch approvals | Rendered: fail before, 8 of 8 after on desktop + phone |
| P10 G1–G2 | Assignment approve/reject: carry Core's status and the workspace; the review dialog holds an unconfirmed decision | Unit and rendered: fail before, pass after |
| P10 G3 | Home quick Approve: pinned, reports Core's receipt, held when unconfirmed | Unit: 5 fail before, 6 pass after |
| P10 G4 | A failed refresh *after* Core answered is not an unconfirmed decision (a flaw in P9's own code) | Unit: fails before, passes after |

## Results (all mocked fixtures), from the original runs at each head

| Check | P9 head `61015430f` | P10 head `6c81146f1` |
|---|---|---|
| Web Vitest (selected folders) | 1,806 passed, 5 skipped | 1,848 passed, 5 skipped |
| `tsc` / ESLint (changed files) / `next build` | exit 0 | exit 0 |
| Full pinned front-journey suite (PW 1.61.1, `next start`) | 81 / 0 / 43 skipped | 85 / 0 / 43 skipped |

Evidence is under `evidence/p9/` and `evidence/p10/`, as originally produced. The commits are byte-identical to those runs. This package's own `verify.sh` run is in `evidence/verify-run.txt`.

## Still open

- **Joined M1:** needs Codex's `cf743f2` replay package and the sanitized Goal-to-SLA trace.
- **AH, ID and SD:** not run. **FRONT-007:** postlaunch.
